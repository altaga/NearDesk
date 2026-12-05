// Local end-to-end check of the NearDesk cloud Worker (wrangler dev --local, local D1).
//   cd apps/cloud && npx wrangler dev --local --port 8787     (in one terminal)
//   node scripts/e2e-local.mjs                                (in another)
// Uses DESK_AUTH_SECRET from .dev.vars to mint sessions; makes a few real, tiny NEAR AI calls.
import { createHmac, randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const vars = Object.fromEntries(
  fs.readFileSync(path.join(here, "..", ".dev.vars"), "utf8").split(/\r?\n/).filter((l) => l.includes("=")).map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)])
);
const BASE = process.env.BASE || "http://127.0.0.1:8787";
const b64u = (b) => Buffer.from(b).toString("base64url");

function mint(sub, isOwner, secret = vars.DESK_AUTH_SECRET, exp = Math.floor(Date.now() / 1000) + 3600) {
  const payload = { exp, iat: 0, is_owner: isOwner, network: "testnet", pk: "ed25519:x", role: isOwner ? "operator_owner" : "guest_fenced", sub };
  const body = b64u(JSON.stringify(payload));
  return `${body}.${b64u(createHmac("sha256", secret).update(body).digest())}`;
}

const run = randomBytes(3).toString("hex");
const OWNER = (process.env.DESK_ADMINS || vars.DESK_ADMINS || "").split(",")[0].trim().toLowerCase();
if (!OWNER) throw new Error("Set DESK_ADMINS in .dev.vars (see .dev.vars.example).");
const GUEST = `guest-${run}.testnet`;
const NOBODY = `nobody-${run}.testnet`;
const owner = mint(OWNER, true);
const guest = mint(GUEST, false);

async function call(method, route, token, body) {
  const res = await fetch(BASE + route, {
    method,
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = {};
  try {
    data = await res.json();
  } catch {}
  return { status: res.status, data };
}

let failed = 0;
const check = (name, ok, extra = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? "  " + extra : ""}`);
  if (!ok) failed++;
};
const chat = (token, tier = "light", text = "Reply with the single word: ok") =>
  call("POST", "/v1/gateway/chat", token, { tier, messages: [{ role: "user", content: text }] });

// ---- auth
check("no token -> 401", (await call("GET", "/v1/budget/me")).status === 401);
check("forged token -> 401", (await call("GET", "/v1/budget/me", mint(GUEST, true, "x".repeat(32)))).status === 401);
check("expired token -> 401", (await call("GET", "/v1/budget/me", mint(GUEST, false, vars.DESK_AUTH_SECRET, 1))).status === 401);
check("guest cannot list budgets", (await call("GET", "/v1/budget/accounts", guest)).status === 403);
check("a board owner who is not an administrator cannot list budgets", (await call("GET", "/v1/budget/accounts", mint(NOBODY, true))).status === 403);
check("guest cannot self-allocate", (await call("PUT", `/v1/budget/accounts/${GUEST}`, guest, { allocated_usd: 5 })).status === 403);

// ---- allocation rules
let r = await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { allocated_usd: 0.5 });
check("owner allocates", r.status === 200 && r.data.allocated_usd === 0.5);
r = await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { add_usd: 0.25 });
check("owner tops up", r.status === 200 && r.data.allocated_usd === 0.75);
r = await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { allocated_usd: 9999 });
check("over-ceiling refused", r.status === 400 && r.data.error?.code === "over_ceiling", r.data.detail);
r = await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { allocated_usd: -1 });
check("negative refused", r.status === 400);
r = await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { allocated_usd: 1, add_usd: 1 });
check("both amounts refused", r.status === 400);
r = await call("PUT", `/v1/budget/accounts/${encodeURIComponent("../etc/passwd")}`, owner, { allocated_usd: 1 });
check("bad account id refused", r.status === 400 || r.status === 404);
r = await call("GET", "/v1/budget/me", guest);
check("guest sees own credit, metered", r.status === 200 && r.data.allocated_usd === 0.75 && r.data.unmetered === false);

// ---- real gateway calls (tiny)
const before = (await call("GET", "/v1/budget", owner)).data;
r = await chat(guest, "light");
check("guest light chat works", r.status === 200 && r.data.ok === true, `model=${r.data.model}`);
check("charged real tokens to the guest", r.data.account_budget?.spent_usd > 0 && r.data.account_budget?.total_tokens > 0, `spent=${r.data.account_budget?.spent_usd} tokens=${r.data.account_budget?.total_tokens}`);
r = await chat(guest, "smart");
check("guest smart chat works", r.status === 200, `model=${r.data.model}`);
r = await chat(guest, "heavy");
check("guest heavy chat works", r.status === 200, `model=${r.data.model}`);
r = await call("POST", "/v1/gateway/chat", guest, { tier: "light", messages: [{ role: "user", content: "Use a tool if you can. Quote 1 NEAR to USDC." }], tools: [{ type: "function", function: { name: "near_intent_quote", description: "quote", parameters: { type: "object", properties: { asset_in: { type: "string" } } } } }] });
check("tools are passed through", r.status === 200 && r.data.ok, `tool_calls=${r.data.result?.choices?.[0]?.message?.tool_calls?.length ?? 0}`);

const after = (await call("GET", "/v1/budget", owner)).data;
check("desk total moved with the spend", after.total_spent_usd > before.total_spent_usd && after.total_calls >= before.total_calls + 4);

// ---- refusals
r = await chat(mint(NOBODY, false));
check("account without credit refused", r.status === 402 && r.data.error?.code === "NO_ACCOUNT_BUDGET");
r = await call("POST", "/v1/gateway/chat", guest, { tier: "ultra", messages: [{ role: "user", content: "hi" }] });
check("unknown tier refused (board cannot pick a model)", r.status === 422);
r = await call("POST", "/v1/gateway/chat", guest, { tier: "light", model: "anthropic/claude-opus-5", messages: [{ role: "user", content: "hi" }] });
check("a model field is ignored (tier decides)", r.status === 200 && r.data.model === "Qwen/Qwen3.8-27B");

// ---- exhaustion + below-spent
const me = (await call("GET", "/v1/budget/me", guest)).data;
r = await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { allocated_usd: me.spent_usd / 2 });
check("cannot set below what was spent", r.status === 400 && r.data.error?.code === "below_spent");
await call("PUT", `/v1/budget/accounts/${GUEST}`, owner, { allocated_usd: Math.round((me.spent_usd + 0.0005) * 1e6) / 1e6 });
r = await chat(guest, "heavy");
check("heavy refused when balance cannot cover worst case", r.status === 402 && r.data.error?.code === "ACCOUNT_BUDGET_EXHAUSTED", r.data.detail?.slice(0, 80));

// ---- concurrency: parallel calls can never overspend the credit
const RACER = `racer-${run}.testnet`;
await call("PUT", `/v1/budget/accounts/${RACER}`, owner, { allocated_usd: 0.012 });
const results = await Promise.all(Array.from({ length: 8 }, () => chat(mint(RACER, false), "light")));
const okCount = results.filter((x) => x.status === 200).length;
const refused = results.filter((x) => x.status === 402).length;
const racer = (await call("GET", "/v1/budget/me", mint(RACER, false))).data;
check("parallel calls: some served, rest refused", okCount >= 1 && refused >= 1 && okCount + refused === 8, `ok=${okCount} refused=${refused}`);
check("parallel calls never overspend the credit", racer.spent_usd <= racer.allocated_usd + 1e-9, `spent=${racer.spent_usd} of ${racer.allocated_usd}`);

// ---- owner is metered but never blocked by an allocation
r = await chat(owner, "light");
check("owner chat works with no allocation", r.status === 200 && r.data.account_budget?.unmetered === true);

// ---- listing + history
r = await call("GET", "/v1/budget/accounts", owner);
check("owner lists accounts", r.status === 200 && r.data.accounts.some((a) => a.account_id === GUEST) && r.data.unallocated_usd <= r.data.ceiling_usd);
r = await call("GET", "/v1/budget/me", guest);
check("history records who changed the credit", r.data.history?.some((h) => h.by === OWNER));

process.exit(failed ? 1 : 0);
