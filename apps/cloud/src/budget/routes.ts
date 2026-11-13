import { Env } from "../env";
import { json } from "../http";
import { Router } from "../router";
import { requireOwner, requireSession } from "../session";
import { deskStatus, getAccount, setAllocation, summary } from "./service";

export function budgetRoutes(router: Router<Env>): void {
  /** Desk-wide spend against the hard ceiling (the header meter). */
  router.get("/v1/budget", async (req, env) => {
    await requireSession(req, env);
    return json(await deskStatus(env));
  });

  /** The caller's own credit. `unmetered` is true for the board owner. */
  router.get("/v1/budget/me", async (req, env) => {
    const session = await requireSession(req, env);
    return json({ ...(await getAccount(env, session.sub)), unmetered: !!session.is_owner });
  });

  /** Owner: every account's credit and how much of the ceiling is still free. */
  router.get("/v1/budget/accounts", async (req, env) => {
    await requireOwner(req, env);
    return json(await summary(env));
  });

  /** Owner: set an account's credit (allocated_usd) or top it up (add_usd). */
  router.put("/v1/budget/accounts/:id", async (req, env, _ctx, params) => {
    const owner = await requireOwner(req, env);
    let body: { allocated_usd?: number | null; add_usd?: number | null } = {};
    try {
      body = await req.json();
    } catch {
      /* empty body is rejected below */
    }
    return json(await setAllocation(env, params.id, body, owner.sub));
  });
}
