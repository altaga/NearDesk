import { Env } from "../env";
import { HttpError, json } from "../http";
import { rateLimit } from "../ratelimit";
import { Router } from "../router";
import { requireSession } from "../session";
import { Deps, TdxVerdict, verifyAttestation } from "./verify";

type Tier = "light" | "smart" | "heavy";
const TIERS: Tier[] = ["light", "smart", "heavy"];

const PHALA_VERIFY = "https://cloud-api.phala.network/api/v1/attestations/verify";
const NRAS = "https://nras.attestation.nvidia.com/v3/attest/gpu";
const NRAS_JWKS = "https://nras.attestation.nvidia.com/.well-known/jwks.json";
const TIMEOUT_MS = 25_000;

async function jsonOrNull(res: Response): Promise<any | null> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

export function liveDeps(env: Env): Deps {
  return {
    async fetchReport(model, nonce) {
      const url = `${env.NEARAI_BASE_URL.replace(/\/$/, "")}/attestation/report?model=${encodeURIComponent(model)}&nonce=${nonce}`;
      const res = await fetch(url, { signal: AbortSignal.timeout(TIMEOUT_MS) });
      return { status: res.status, body: res.ok ? await jsonOrNull(res) : null };
    },
    async verifyTdx(quoteHex): Promise<TdxVerdict | null> {
      try {
        const res = await fetch(PHALA_VERIFY, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ hex: quoteHex }),
          signal: AbortSignal.timeout(TIMEOUT_MS),
        });
        const data = await jsonOrNull(res);
        if (!data?.quote) return null;
        // The verdict is quote.verified; `success` only means the request was processed.
        return { verified: data.quote.verified === true, reportdata: data.quote.body?.reportdata, mrtd: data.quote.body?.mrtd };
      } catch {
        return null;
      }
    },
    async nras(payload) {
      try {
        const res = await fetch(NRAS, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(TIMEOUT_MS),
        });
        return res.ok ? await jsonOrNull(res) : null;
      } catch {
        return null;
      }
    },
    async jwks() {
      try {
        const res = await fetch(NRAS_JWKS, { signal: AbortSignal.timeout(TIMEOUT_MS) });
        return res.ok ? await jsonOrNull(res) : null;
      } catch {
        return null;
      }
    },
    now: () => Math.floor(Date.now() / 1000),
  };
}

/** GET /v1/attestation?tier=light|smart|heavy: verify, now, that the tier's model runs in a TEE. */
export function attestationRoutes(router: Router<Env>): void {
  router.get("/v1/attestation", async (req, env) => {
    const session = await requireSession(req, env);
    await rateLimit(env, `attest:${session.sub}`, 10, 60);
    const tier = (new URL(req.url).searchParams.get("tier") ?? "light") as Tier;
    if (!TIERS.includes(tier)) throw new HttpError(422, "invalid_field", "tier must be light, smart or heavy.");
    const model = { light: env.TIER_LIGHT, smart: env.TIER_SMART, heavy: env.TIER_HEAVY }[tier];
    const verdict = await verifyAttestation(model, liveDeps(env));
    return json({ ok: true, tier, ...verdict });
  });
}
