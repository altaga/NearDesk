import { Env } from "../env";
import { clientIp, json, readJson, str } from "../http";
import { rateLimit } from "../ratelimit";
import { Router } from "../router";
import { forbidJudge, forbidSandbox, requireSession } from "../session";
import { claimCode, pollPairing, startPairing } from "./service";

export function pairingRoutes(router: Router<Env>): void {
  /** The board, during local setup, asks for a code to show the operator. */
  router.post("/v1/pair/start", async (req, env) => {
    await rateLimit(env, `pair-start:${clientIp(req)}`, 10, 600);
    const body = await readJson(req);
    return json(
      await startPairing(
        env,
        str(body, "name", { max: 120, optional: true }),
        str(body, "hostname", { max: 120, optional: true }),
        str(body, "board_id", { max: 60, optional: true })
      )
    );
  });

  /** The board polls until the operator claims the code; the device token arrives once. */
  router.post("/v1/pair/poll", async (req, env) => {
    await rateLimit(env, `pair-poll:${clientIp(req)}`, 90, 60);
    const body = await readJson(req);
    return json(await pollPairing(env, str(body, "poll_token", { max: 200 })));
  });

  /** The signed-in operator claims the code shown by their board. */
  router.post("/v1/pair/claim", async (req, env) => {
    const session = await requireSession(req, env);
    forbidJudge(session);
    forbidSandbox(session);
    await rateLimit(env, `pair-claim:${session.sub}`, 10, 600);
    const body = await readJson(req);
    return json(await claimCode(env, session, str(body, "code", { min: 8, max: 12 })));
  });
}
