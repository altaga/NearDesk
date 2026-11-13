/**
 * TEE attestation, actually verified.
 *
 * NEAR AI Cloud serves some models from Intel TDX confidential VMs with NVIDIA Confidential
 * Computing GPUs, and publishes the evidence. Showing that evidence proves nothing; this module
 * checks it:
 *
 *  1. Freshness: we choose a random nonce, ask for a report bound to it, and require every part of
 *     the evidence to echo it. An old report cannot be replayed.
 *  2. Binding: the TDX quote's signed `report_data` must be exactly (signing key || nonce). That is
 *     what ties "this enclave" to "the key that signs the model's answers" and to OUR nonce. We parse
 *     the quote ourselves for this and do not take the verifier's word for it.
 *  3. The quote itself: Intel's certificate chain, the quote signature and the TCB status are
 *     verified by a DCAP verifier (Phala's, a third party; reported in `trust`). We require its
 *     verdict `quote.verified` AND that what it parsed matches what we parsed.
 *  4. The GPUs: NVIDIA's attestation service (NRAS) checks the evidence of every GPU and returns
 *     signed JWTs; we verify their signatures against NVIDIA's published keys ourselves, the claims,
 *     and that they carry our nonce.
 *
 * A model with no such evidence (an external provider) is reported `confidential: false`, never
 * silently passed.
 */

export interface Check {
  name: string;
  ok: boolean;
  detail?: string;
}

export interface TdxVerdict {
  verified: boolean;
  reportdata?: string; // as parsed by the verifier, with or without 0x
  mrtd?: string;
  error?: string;
}

export interface Deps {
  fetchReport(model: string, nonce: string): Promise<{ status: number; body: any }>;
  verifyTdx(quoteHex: string): Promise<TdxVerdict | null>;
  nras(payload: unknown): Promise<any | null>;
  jwks(): Promise<{ keys: any[] } | null>;
  now(): number; // unix seconds
}

export interface Verdict {
  verified: boolean;
  confidential: boolean;
  model: string;
  nonce: string;
  checks: Check[];
  signing: { gateway?: { algo: string; address: string }; model?: { algo: string; address: string } };
  measurements: { gateway?: Record<string, string>; model?: Record<string, string> };
  gpus: { count: number; arch?: string };
  trust: { tdx: string; gpu: string; note: string };
  fetched_at: number;
}

const NRAS_ISSUER = "https://nras.attestation.nvidia.com";

// ------------------------------------------------------------------------------------- bytes
export function hexToBytes(hex: string): Uint8Array {
  const clean = hex.replace(/^0x/i, "").trim();
  if (clean.length % 2 !== 0 || !/^[0-9a-fA-F]*$/.test(clean)) throw new Error("bad hex");
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
}

export const bytesToHex = (b: Uint8Array): string => Array.from(b).map((x) => x.toString(16).padStart(2, "0")).join("");

function b64urlToBytes(value: string): Uint8Array {
  const padded = value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (value.length % 4)) % 4);
  return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
}

export function randomNonce(): string {
  return bytesToHex(crypto.getRandomValues(new Uint8Array(32)));
}

// ----------------------------------------------------------------------------- TDX quote layout
export interface ParsedQuote {
  version: number;
  teeType: number;
  mrtd: string;
  rtmr: string[];
  reportData: string; // 64 bytes, hex
}

/**
 * Pull the fields we bind against out of an Intel TDX quote (v4): 48 byte header, then the 584 byte
 * TD report body. Offsets within the body: mrtd at 136, rtmr0..3 at 328, report_data at 520.
 */
export function parseTdxQuote(quoteHex: string): ParsedQuote {
  const raw = hexToBytes(quoteHex);
  if (raw.length < 48 + 584) throw new Error("the quote is too short to be a TDX quote");
  const version = raw[0] | (raw[1] << 8);
  const teeType = raw[4] | (raw[5] << 8) | (raw[6] << 16) | (raw[7] << 24);
  const body = raw.slice(48, 48 + 584);
  return {
    version,
    teeType,
    mrtd: bytesToHex(body.slice(136, 184)),
    rtmr: [0, 1, 2, 3].map((i) => bytesToHex(body.slice(328 + i * 48, 328 + (i + 1) * 48))),
    reportData: bytesToHex(body.slice(520, 584)),
  };
}

/** What report_data must be: the signing key (left padded to 32 bytes) followed by our nonce. */
export function expectedReportData(signingAddress: string, nonceHex: string): string {
  const address = hexToBytes(signingAddress);
  if (address.length > 32) throw new Error("signing address longer than 32 bytes");
  const padded = new Uint8Array(32);
  padded.set(address, 0); // an ECDSA address (20 bytes) is followed by zero padding; an Ed25519 key fills it
  return bytesToHex(padded) + nonceHex.toLowerCase();
}

// ----------------------------------------------------------------------------------- NVIDIA JWTs
export interface JwtResult {
  ok: boolean;
  reason?: string;
  claims?: Record<string, any>;
}

/** Verify an ES384 JWT from NRAS: signature against NVIDIA's key set, issuer, expiry, verdict and nonce. */
export async function verifyNvidiaJwt(
  jwt: string,
  jwks: { keys: any[] },
  nonceHex: string,
  nowSeconds: number,
  kind: "overall" | "gpu" = "overall"
): Promise<JwtResult> {
  const parts = jwt.split(".");
  if (parts.length !== 3) return { ok: false, reason: "not a JWT" };
  let header: any;
  let claims: any;
  try {
    header = JSON.parse(new TextDecoder().decode(b64urlToBytes(parts[0])));
    claims = JSON.parse(new TextDecoder().decode(b64urlToBytes(parts[1])));
  } catch {
    return { ok: false, reason: "malformed JWT" };
  }
  if (header.alg !== "ES384") return { ok: false, reason: `unexpected algorithm ${header.alg}` };
  const jwk = jwks.keys.find((k) => k.kid === header.kid);
  if (!jwk) return { ok: false, reason: "the signing key is not in NVIDIA's published key set" };
  try {
    const key = await crypto.subtle.importKey("jwk", { kty: jwk.kty, crv: jwk.crv, x: jwk.x, y: jwk.y, ext: true }, { name: "ECDSA", namedCurve: "P-384" }, false, ["verify"]);
    const signed = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
    const valid = await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-384" }, key, b64urlToBytes(parts[2]), signed);
    if (!valid) return { ok: false, reason: "the signature does not verify" };
  } catch (exc) {
    return { ok: false, reason: `signature check failed: ${String(exc)}` };
  }
  if (claims.iss !== NRAS_ISSUER) return { ok: false, reason: `unexpected issuer ${claims.iss}` };
  if (typeof claims.exp === "number" && claims.exp < nowSeconds) return { ok: false, reason: "the token has expired" };
  if (kind === "overall") {
    if (claims["x-nvidia-overall-att-result"] !== true) return { ok: false, reason: "NVIDIA did not attest the GPUs (overall result is not true)" };
  } else {
    // A single GPU's token: measurements matched, secure boot on, debug off, report signed by the GPU.
    const good = claims.measres === "success" && claims.secboot === true && claims.dbgstat === "disabled" && claims["x-nvidia-gpu-attestation-report-signature-verified"] === true;
    if (!good) return { ok: false, reason: "this GPU's measurements, secure boot, debug state or report signature are not clean" };
  }
  if (String(claims.eat_nonce || "").toLowerCase() !== nonceHex.toLowerCase()) return { ok: false, reason: "the token does not carry our nonce (a replay?)" };
  return { ok: true, claims };
}

// ------------------------------------------------------------------------------- the whole thing
export async function verifyAttestation(model: string, deps: Deps, nonce: string = randomNonce()): Promise<Verdict> {
  const checks: Check[] = [];
  const add = (name: string, ok: boolean, detail = "") => {
    checks.push({ name, ok, detail });
    return ok;
  };
  const verdict: Verdict = {
    verified: false,
    confidential: false,
    model,
    nonce,
    checks,
    signing: {},
    measurements: {},
    gpus: { count: 0 },
    trust: {
      tdx: "Phala DCAP verifier (third party): Intel certificate chain, quote signature and TCB status",
      gpu: "NVIDIA NRAS: JWTs verified here against NVIDIA's published keys",
      note: "Binding (report_data = signing key || nonce), freshness and the GPU token signatures are checked here, not taken on trust.",
    },
    fetched_at: deps.now(),
  };

  // -- the report, bound to our nonce
  const report = await deps.fetchReport(model, nonce);
  if (report.status !== 200 || !report.body) {
    add("report_fetched", false, `NEAR AI Cloud answered HTTP ${report.status}: this model has no attestation report`);
    return verdict;
  }
  add("report_fetched", true);
  const gateway = report.body.gateway_attestation;
  const modelAtt = (report.body.model_attestations || [])[0];

  add("nonce_echoed_by_gateway", String(gateway?.request_nonce || "").toLowerCase() === nonce, "the report is bound to a nonce we just chose");
  if (!modelAtt || !modelAtt.intel_quote) {
    add("model_runs_in_a_tee", false, "no Intel TDX quote for this model: it is served outside a confidential VM (an external provider)");
    return verdict;
  }
  add("nonce_echoed_by_model", String(modelAtt.request_nonce || "").toLowerCase() === nonce);

  verdict.signing = {
    gateway: gateway ? { algo: gateway.signing_algo, address: gateway.signing_address } : undefined,
    model: { algo: modelAtt.signing_algo, address: modelAtt.signing_address },
  };

  // -- each quote: parse it ourselves, bind it, then have it cryptographically verified
  const quotes: Array<{ label: "gateway" | "model"; quote: string; signingAddress: string }> = [];
  if (gateway?.intel_quote) quotes.push({ label: "gateway", quote: gateway.intel_quote, signingAddress: gateway.signing_address });
  quotes.push({ label: "model", quote: modelAtt.intel_quote, signingAddress: modelAtt.signing_address });

  for (const q of quotes) {
    let parsed: ParsedQuote;
    try {
      parsed = parseTdxQuote(q.quote);
    } catch (exc) {
      add(`${q.label}_quote_is_tdx`, false, String(exc));
      continue;
    }
    add(`${q.label}_quote_is_tdx`, parsed.version === 4 && parsed.teeType === 0x81, `version ${parsed.version}, tee type 0x${parsed.teeType.toString(16)}`);
    verdict.measurements[q.label] = { mrtd: parsed.mrtd, rtmr0: parsed.rtmr[0], rtmr1: parsed.rtmr[1], rtmr2: parsed.rtmr[2], rtmr3: parsed.rtmr[3] };

    let expected = "";
    try {
      expected = expectedReportData(q.signingAddress, nonce);
    } catch {
      /* reported below */
    }
    add(`${q.label}_report_data_binds_signing_key_and_nonce`, expected !== "" && parsed.reportData === expected, "the signed report_data is exactly (signing key || our nonce)");

    const tdx = await deps.verifyTdx(q.quote);
    if (!tdx) {
      add(`${q.label}_quote_signature_verified`, false, "the quote verifier could not be reached");
    } else {
      const sameData = (tdx.reportdata || "").replace(/^0x/i, "").toLowerCase() === parsed.reportData;
      const sameMrtd = (tdx.mrtd || "").replace(/^0x/i, "").toLowerCase() === parsed.mrtd;
      add(`${q.label}_quote_signature_verified`, tdx.verified === true && sameData && sameMrtd, tdx.verified ? "Intel chain, signature and TCB verified" : "the verifier rejected the quote");
    }
  }

  // -- the GPUs
  const evidence = modelAtt.nvidia_payload ? safeJson(modelAtt.nvidia_payload) : null;
  if (!evidence || !Array.isArray(evidence.evidence_list) || evidence.evidence_list.length === 0) {
    add("gpu_evidence_present", false, "no NVIDIA GPU evidence");
  } else {
    verdict.gpus = { count: evidence.evidence_list.length, arch: evidence.arch };
    add("gpu_evidence_present", true, `${evidence.evidence_list.length} GPU(s), ${evidence.arch}`);
    add("gpu_evidence_carries_our_nonce", String(evidence.nonce || "").toLowerCase() === nonce);
    const answer = await deps.nras(evidence);
    const keys = await deps.jwks();
    const overall = Array.isArray(answer) ? answer[0]?.[1] : null;
    if (!overall || !keys) {
      add("gpu_attestation_verified_by_nvidia", false, "NVIDIA's attestation service or key set could not be read");
    } else {
      const result = await verifyNvidiaJwt(overall, keys, nonce, deps.now());
      add("gpu_attestation_verified_by_nvidia", result.ok, result.ok ? "NRAS overall result true; signature verified against NVIDIA's keys; our nonce echoed" : result.reason);
      const perGpu = (answer[1] || {}) as Record<string, string>;
      let verifiedGpus = 0;
      for (const jwt of Object.values(perGpu)) {
        if ((await verifyNvidiaJwt(jwt, keys, nonce, deps.now(), "gpu")).ok) verifiedGpus++;
      }
      add("every_gpu_token_verifies", verifiedGpus === evidence.evidence_list.length, `${verifiedGpus} of ${evidence.evidence_list.length}`);
    }
  }

  verdict.verified = checks.every((c) => c.ok);
  verdict.confidential = verdict.verified;
  return verdict;
}

function safeJson(text: string): any | null {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}
