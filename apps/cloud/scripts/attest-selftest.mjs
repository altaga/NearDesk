// Live self-test of the TEE verifier: one honest run and several forged ones.
//   node --experimental-strip-types scripts/attest-selftest.mjs
import { verifyAttestation, parseTdxQuote, expectedReportData } from "../src/attestation/verify.ts";

const BASE = "https://cloud-api.near.ai/v1";
const live = {
  async fetchReport(model, nonce) {
    const r = await fetch(`${BASE}/attestation/report?model=${encodeURIComponent(model)}&nonce=${nonce}`);
    return { status: r.status, body: r.ok ? await r.json() : null };
  },
  async verifyTdx(hex) {
    const r = await (await fetch("https://cloud-api.phala.network/api/v1/attestations/verify", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ hex }) })).json();
    return r.quote ? { verified: r.quote.verified === true, reportdata: r.quote.body?.reportdata, mrtd: r.quote.body?.mrtd } : null;
  },
  async nras(p) {
    const r = await fetch("https://nras.attestation.nvidia.com/v3/attest/gpu", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(p) });
    return r.ok ? r.json() : null;
  },
  async jwks() {
    return (await fetch("https://nras.attestation.nvidia.com/.well-known/jwks.json")).json();
  },
  now: () => Math.floor(Date.now() / 1000),
};

let failed = 0;
const check = (name, ok, extra = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? "  " + extra : ""}`);
  if (!ok) failed++;
};
const failing = (v) => v.checks.filter((c) => !c.ok).map((c) => c.name);
const MODEL = process.argv[2] || "Qwen/Qwen3.8-27B";

// unit: layout and expected report_data
const nonce = "ab".repeat(32);
check("expectedReportData pads a 20 byte ECDSA address", expectedReportData("0x" + "11".repeat(20), nonce) === "11".repeat(20) + "00".repeat(12) + nonce);

// honest
const good = await verifyAttestation(MODEL, live);
check("an honest report verifies end to end", good.verified && good.confidential, failing(good).join(","));
check("GPUs were counted", good.gpus.count > 0, String(good.gpus.count));

// wrong nonce echoed (replay of an older report)
const old = await live.fetchReport(MODEL, "cd".repeat(32));
const replay = await verifyAttestation(MODEL, { ...live, fetchReport: async () => old });
check("a replayed report (other nonce) is rejected", !replay.verified && failing(replay).includes("nonce_echoed_by_gateway"), failing(replay).join(","));

// report_data tampered: swap the signing address
const tamperKey = await verifyAttestation(MODEL, {
  ...live,
  fetchReport: async (m, n) => {
    const r = await live.fetchReport(m, n);
    r.body.model_attestations[0].signing_address = "0x" + "22".repeat(20);
    return r;
  },
});
check("a swapped signing key breaks the report_data binding", !tamperKey.verified && failing(tamperKey).includes("model_report_data_binds_signing_key_and_nonce"), failing(tamperKey).join(","));

// quote bytes tampered: the verifier must reject it
const tamperQuote = await verifyAttestation(MODEL, {
  ...live,
  fetchReport: async (m, n) => {
    const r = await live.fetchReport(m, n);
    const q = r.body.model_attestations[0].intel_quote;
    const at = 2 * (48 + 136);
    r.body.model_attestations[0].intel_quote = q.slice(0, at) + (q[at] === "0" ? "1" : "0") + q.slice(at + 1);
    return r;
  },
});
check("an altered quote (mrtd) is rejected", !tamperQuote.verified, failing(tamperQuote).join(","));

// GPU token from another nonce / forged
const tamperGpu = await verifyAttestation(MODEL, { ...live, nras: async (p) => {
  const a = await live.nras(p);
  const jwt = a[0][1].split(".");
  jwt[2] = jwt[2].slice(0, -4) + (jwt[2].endsWith("AAAA") ? "BBBB" : "AAAA");
  a[0][1] = jwt.join(".");
  return a;
} });
check("a GPU token with a broken signature is rejected", !tamperGpu.verified && failing(tamperGpu).includes("gpu_attestation_verified_by_nvidia"), failing(tamperGpu).join(","));

// verifier unreachable must not pass
const noVerifier = await verifyAttestation(MODEL, { ...live, verifyTdx: async () => null });
check("an unreachable quote verifier fails closed", !noVerifier.verified);

// model with no attestation at all
const none = await verifyAttestation(MODEL, { ...live, fetchReport: async () => ({ status: 503, body: null }) });
check("a model without attestation is reported as not confidential", !none.confidential && !none.verified);

// parse sanity
const raw = await live.fetchReport(MODEL, nonce);
const p = parseTdxQuote(raw.body.model_attestations[0].intel_quote);
check("quote parses as TDX v4", p.version === 4 && p.teeType === 0x81);

process.exit(failed ? 1 : 0);
