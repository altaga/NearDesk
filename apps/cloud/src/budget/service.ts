/**
 * AI credit per NEAR account, and the desk-wide ceiling.
 *
 * Every rule is enforced by one conditional SQL statement, so two concurrent
 * calls can never both spend the same credit:
 *  - a call first *reserves* its worst-case cost (the UPDATE only matches if
 *    the balance covers it), then *settles* at the real cost, or releases;
 *  - allocations can never promise more than the ceiling in total, nor sit
 *    below what an account already spent.
 * A desk administrator is never blocked by an allocation (the ceiling still applies).
 */

import { Env, nowSec } from "../env";
import { HttpError } from "../http";

const MICRO = 1_000_000;
const ACCOUNT_RE = /^[a-z0-9][a-z0-9._-]{1,63}$/;

export const toMicro = (usd: number) => Math.round(usd * MICRO);
export const fromMicro = (u: number) => Math.round(u) / MICRO;

export function normalizeAccount(accountId: string): string {
  const account = (accountId || "").trim().toLowerCase();
  if (!ACCOUNT_RE.test(account)) {
    throw new HttpError(400, "invalid_account", `'${accountId}' is not a valid NEAR account id.`);
  }
  return account;
}

/** Desk-wide AI ceiling in micro-USD. Non-finite / non-positive env values fall back to $10. */
export const ceilingU = (env: Env) => {
  const raw = Number(env.DESK_CEILING_USD);
  return toMicro(Number.isFinite(raw) && raw > 0 ? raw : 10);
};

type Row = {
  account_id: string;
  allocated_u: number;
  spent_u: number;
  reserved_u: number;
  prompt_tokens: number;
  completion_tokens: number;
  calls: number;
  updated_at: number;
};

function view(account: string, row: Row | null, history: unknown[] = []) {
  const allocated = row?.allocated_u ?? 0;
  const spent = row?.spent_u ?? 0;
  return {
    account_id: account,
    allocated_usd: fromMicro(allocated),
    spent_usd: fromMicro(spent),
    remaining_usd: fromMicro(Math.max(0, allocated - spent - (row?.reserved_u ?? 0))),
    percent_used: allocated > 0 ? Math.round(Math.min(100, (spent / allocated) * 100) * 100) / 100 : 0,
    prompt_tokens: row?.prompt_tokens ?? 0,
    completion_tokens: row?.completion_tokens ?? 0,
    total_tokens: (row?.prompt_tokens ?? 0) + (row?.completion_tokens ?? 0),
    calls: row?.calls ?? 0,
    updated_at: row?.updated_at ?? 0,
    history,
  };
}

async function historyOf(env: Env, account: string) {
  const { results } = await env.DB.prepare(
    "SELECT created_at AS ts, by_account AS by, action, from_u, to_u FROM credit_events WHERE account_id = ?1 ORDER BY id DESC LIMIT 10"
  )
    .bind(account)
    .all<{ ts: number; by: string; action: string; from_u: number; to_u: number }>();
  return results.reverse().map((e) => ({ ts: e.ts, by: e.by, action: e.action, from: fromMicro(e.from_u), to: fromMicro(e.to_u) }));
}

export async function getAccount(env: Env, accountId: string) {
  const account = normalizeAccount(accountId);
  const row = await env.DB.prepare("SELECT * FROM account_credits WHERE account_id = ?1").bind(account).first<Row>();
  return view(account, row, await historyOf(env, account));
}

export async function summary(env: Env) {
  const { results } = await env.DB.prepare("SELECT * FROM account_credits ORDER BY account_id").all<Row>();
  const accounts = results.map((r) => view(r.account_id, r));
  const allocated = results.reduce((s, r) => s + r.allocated_u, 0);
  const ceiling = ceilingU(env);
  return {
    ceiling_usd: fromMicro(ceiling),
    allocated_usd: fromMicro(allocated),
    unallocated_usd: fromMicro(Math.max(0, ceiling - allocated)),
    spent_usd: fromMicro(results.reduce((s, r) => s + r.spent_u, 0)),
    accounts,
  };
}

/** Desk-wide status against the hard ceiling (same shape the header meter reads). */
export async function deskStatus(env: Env) {
  const t = await env.DB.prepare("SELECT * FROM desk_totals WHERE id = 1").first<{
    spent_u: number;
    reserved_u: number;
    prompt_tokens: number;
    completion_tokens: number;
    calls: number;
  }>();
  const ceiling = ceilingU(env);
  const spent = t?.spent_u ?? 0;
  return {
    max_budget_usd: fromMicro(ceiling),
    warning_budget_usd: fromMicro(Math.round(ceiling * 0.8)),
    total_spent_usd: fromMicro(spent),
    remaining_budget_usd: fromMicro(Math.max(0, ceiling - spent - (t?.reserved_u ?? 0))),
    percent_used: ceiling > 0 ? Math.round(Math.min(100, (spent / ceiling) * 100) * 100) / 100 : 100,
    total_calls: t?.calls ?? 0,
    total_prompt_tokens: t?.prompt_tokens ?? 0,
    total_completion_tokens: t?.completion_tokens ?? 0,
    hard_limit_reached: spent >= ceiling,
    warning_reached: spent >= Math.round(ceiling * 0.8),
  };
}

/** Set an account's credit to an absolute amount, or add to it. One of the two. */
export async function setAllocation(
  env: Env,
  accountId: string,
  change: { allocated_usd?: number | null; add_usd?: number | null },
  by: string
) {
  const hasSet = change.allocated_usd != null;
  const hasAdd = change.add_usd != null;
  if (hasSet === hasAdd) throw new HttpError(400, "invalid_amount", "Send exactly one of allocated_usd or add_usd.");
  const amount = Number(hasSet ? change.allocated_usd : change.add_usd);
  if (!Number.isFinite(amount) || (hasSet && amount < 0) || (hasAdd && amount === 0)) {
    throw new HttpError(400, "invalid_amount", "The budget must be a valid amount.");
  }
  const account = normalizeAccount(accountId);
  const ceiling = ceilingU(env);
  const now = nowSec();

  await env.DB.prepare("INSERT OR IGNORE INTO account_credits (account_id, updated_at) VALUES (?1, ?2)").bind(account, now).run();

  for (let attempt = 0; attempt < 4; attempt++) {
    const row = (await env.DB.prepare("SELECT * FROM account_credits WHERE account_id = ?1").bind(account).first<Row>())!;
    const target = hasSet ? toMicro(amount) : row.allocated_u + toMicro(amount);
    if (target < 0) throw new HttpError(400, "invalid_amount", "The budget cannot go below zero.");
    if (target < row.spent_u + row.reserved_u) {
      throw new HttpError(
        400,
        "below_spent",
        `${account} already spent $${fromMicro(row.spent_u).toFixed(4)}; the budget cannot be set below that.`
      );
    }
    // One statement checks the ceiling and the optimistic version, so concurrent
    // allocations cannot jointly exceed the ceiling.
    const res = await env.DB.prepare(
      `UPDATE account_credits SET allocated_u = ?2, updated_at = ?3
       WHERE account_id = ?1 AND allocated_u = ?4
         AND (SELECT COALESCE(SUM(allocated_u), 0) FROM account_credits WHERE account_id != ?1) + ?2 <= ?5`
    )
      .bind(account, target, now, row.allocated_u, ceiling)
      .run();
    if (res.meta.changes === 1) {
      await env.DB.prepare(
        "INSERT INTO credit_events (account_id, by_account, action, from_u, to_u, created_at) VALUES (?1, ?2, 'allocate', ?3, ?4, ?5)"
      )
        .bind(account, by, row.allocated_u, target, now)
        .run();
      return getAccount(env, account);
    }
    const others = (
      await env.DB.prepare("SELECT COALESCE(SUM(allocated_u), 0) AS s FROM account_credits WHERE account_id != ?1")
        .bind(account)
        .first<{ s: number }>()
    )!.s;
    if (others + target > ceiling) {
      throw new HttpError(
        400,
        "over_ceiling",
        `That would allocate $${fromMicro(others + target).toFixed(2)}, above the $${fromMicro(ceiling).toFixed(2)} desk ceiling ` +
          `($${fromMicro(Math.max(0, ceiling - others)).toFixed(2)} is still unallocated).`
      );
    }
    // otherwise the row moved under us: retry with the fresh value
  }
  throw new HttpError(409, "conflict", "The budget changed while saving. Try again.");
}

/** Hold the worst-case cost of a call. Throws if the account or the desk cannot cover it. */
export async function reserve(env: Env, accountId: string, isAdmin: boolean, needU: number): Promise<void> {
  const account = normalizeAccount(accountId);
  const ceiling = ceilingU(env);

  const desk = await env.DB.prepare(
    "UPDATE desk_totals SET reserved_u = reserved_u + ?1 WHERE id = 1 AND spent_u + reserved_u + ?1 <= ?2"
  )
    .bind(needU, ceiling)
    .run();
  if (desk.meta.changes !== 1) {
    throw new HttpError(402, "DESK_BUDGET_EXHAUSTED", "The desk's AI budget ceiling has been reached. Outbound calls are halted.");
  }

  await env.DB.prepare("INSERT OR IGNORE INTO account_credits (account_id, updated_at) VALUES (?1, ?2)").bind(account, nowSec()).run();

  try {
    if (isAdmin) {
      // An administrator is bounded by the ceiling only. Still counted on their own row.
      await env.DB.prepare("UPDATE account_credits SET reserved_u = reserved_u + ?2 WHERE account_id = ?1").bind(account, needU).run();
      return;
    }

    const res = await env.DB.prepare(
      "UPDATE account_credits SET reserved_u = reserved_u + ?2 WHERE account_id = ?1 AND allocated_u - spent_u - reserved_u >= ?2"
    )
      .bind(account, needU)
      .run();
    if (res.meta.changes === 1) return;

    await env.DB.prepare("UPDATE desk_totals SET reserved_u = reserved_u - ?1 WHERE id = 1").bind(needU).run();
    const row = await env.DB.prepare("SELECT * FROM account_credits WHERE account_id = ?1").bind(account).first<Row>();
    if (!row || row.allocated_u <= 0) {
      throw new HttpError(402, "NO_ACCOUNT_BUDGET", `${account} has no AI budget. Ask a desk administrator to allocate credits to it.`);
    }
    const left = Math.max(0, row.allocated_u - row.spent_u - row.reserved_u);
    throw new HttpError(
      402,
      "ACCOUNT_BUDGET_EXHAUSTED",
      `${account} has $${fromMicro(left).toFixed(4)} of AI budget left, and this call can cost up to $${fromMicro(needU).toFixed(4)}. ` +
        `Pick a lighter tier or ask a desk administrator for more credits.`
    );
  } catch (err) {
    // Desk reservation succeeded; if the account step throws for any reason other
    // than a deliberate 402 we already released above, put the desk hold back.
    if (err instanceof HttpError && (err.code === "NO_ACCOUNT_BUDGET" || err.code === "ACCOUNT_BUDGET_EXHAUSTED")) {
      throw err;
    }
    await env.DB.prepare("UPDATE desk_totals SET reserved_u = MAX(0, reserved_u - ?1) WHERE id = 1").bind(needU).run();
    throw err;
  }
}

/** The call failed upstream: give the reservation back. */
export async function release(env: Env, accountId: string, needU: number): Promise<void> {
  const account = normalizeAccount(accountId);
  await env.DB.batch([
    env.DB.prepare("UPDATE desk_totals SET reserved_u = MAX(0, reserved_u - ?1) WHERE id = 1").bind(needU),
    env.DB.prepare("UPDATE account_credits SET reserved_u = MAX(0, reserved_u - ?2) WHERE account_id = ?1").bind(account, needU),
  ]);
}

/** The call finished: swap the reservation for the real cost, and write the ledger. */
export async function settle(
  env: Env,
  accountId: string,
  needU: number,
  usage: { tier: string; model: string; costU: number; promptTokens: number; completionTokens: number }
): Promise<void> {
  const account = normalizeAccount(accountId);
  const now = nowSec();
  await env.DB.batch([
    env.DB.prepare(
      `UPDATE desk_totals SET reserved_u = MAX(0, reserved_u - ?1), spent_u = spent_u + ?2,
         prompt_tokens = prompt_tokens + ?3, completion_tokens = completion_tokens + ?4, calls = calls + 1 WHERE id = 1`
    ).bind(needU, usage.costU, usage.promptTokens, usage.completionTokens),
    env.DB.prepare(
      `UPDATE account_credits SET reserved_u = MAX(0, reserved_u - ?2), spent_u = spent_u + ?3,
         prompt_tokens = prompt_tokens + ?4, completion_tokens = completion_tokens + ?5, calls = calls + 1, updated_at = ?6
       WHERE account_id = ?1`
    ).bind(account, needU, usage.costU, usage.promptTokens, usage.completionTokens, now),
    env.DB.prepare(
      "INSERT INTO usage_ledger (account_id, tier, model, prompt_tokens, completion_tokens, cost_u, created_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)"
    ).bind(account, usage.tier, usage.model, usage.promptTokens, usage.completionTokens, usage.costU, now),
  ]);
}
