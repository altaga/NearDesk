import { Env, nowSec } from "../env";
import { HttpError } from "../http";

const NONCE_RE = /^[a-f0-9]{16,64}$/i;
const MAX_AGE_SEC = 300;

/** Atomically consume a one-time auth nonce. Returns false if already used. */
export async function consumeAuthNonce(env: Env, nonce: string): Promise<boolean> {
  const n = (nonce || "").trim();
  if (!NONCE_RE.test(n)) return false;
  const at = nowSec();
  // Drop stale rows opportunistically (best-effort cleanup).
  await env.DB.prepare("DELETE FROM auth_nonces WHERE consumed_at < ?1").bind(at - MAX_AGE_SEC * 2).run();
  const res = await env.DB.prepare(
    "INSERT OR IGNORE INTO auth_nonces (nonce, consumed_at) VALUES (?1, ?2)"
  )
    .bind(n, at)
    .run();
  return (res.meta.changes ?? 0) === 1;
}

export async function requireServiceSecret(req: Request, env: Env): Promise<void> {
  const secret = (env.DESK_AUTH_SECRET || "").trim();
  const presented = (req.headers.get("x-desk-service") || "").trim();
  if (!secret || secret.length < 16 || !presented) {
    throw new HttpError(401, "unauthorized", "Service credential required.");
  }
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(`neardesk-svc|${secret}`)),
    crypto.subtle.digest("SHA-256", enc.encode(`neardesk-svc|${presented}`)),
  ]);
  if (!crypto.subtle.timingSafeEqual(new Uint8Array(a), new Uint8Array(b))) {
    throw new HttpError(401, "unauthorized", "Service credential required.");
  }
}
