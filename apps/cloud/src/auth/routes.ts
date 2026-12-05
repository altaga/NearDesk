import { Env } from "../env";
import { json } from "../http";
import { Router } from "../router";
import { consumeAuthNonce, requireServiceSecret } from "./nonce";

export function authRoutes(router: Router<Env>): void {
  /** Desk BFF only: mark a challenge nonce consumed (single-use across all instances). */
  router.post("/v1/auth/nonce/consume", async (req, env) => {
    await requireServiceSecret(req, env);
    let body: { nonce?: string } = {};
    try {
      body = await req.json();
    } catch {
      /* rejected below */
    }
    const ok = await consumeAuthNonce(env, body.nonce || "");
    if (!ok) {
      return json({ ok: false, reason: "already_used_or_invalid" }, 409);
    }
    return json({ ok: true });
  });
}
