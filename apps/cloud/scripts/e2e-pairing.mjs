// End to end: pair a board once (local setup), then reach it only through the cloud.
//   node scripts/e2e-pairing.mjs
// Needs an UNPAIRED board at BOARD (default http://127.0.0.1:8000) and the deployed (or local) cloud at CLOUD.
// Uses DESK_AUTH_SECRET from .dev.vars to mint test sessions. Leaves the board unpaired again at the end.
import { createHmac, randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const vars = Object.fromEntries(
  fs.readFileSync(path.join(here, "..", ".dev.vars"), "utf8").split(/\r?\n/).filter((l) => l.includes("=")).map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)])
);
const BOARD = process.env.BOARD || "http://127.0.0.1:8000";
const CLOUD = process.env.CLOUD || "https://neardesk-cloud.devops-640.workers.dev";
const b64u = (b) => Buffer.from(b).toString("base64url");
const mint = (sub, isOwner = false) => {
  const body = b64u(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600, iat: 0, is_owner: isOwner, network: "testnet", pk: "ed25519:x", role: isOwner ? "operator_owner" : "guest_fenced", sub }));
  return `${body}.${b64u(createHmac("sha256", vars.DESK_AUTH_SECRET).update(body).digest())}`;
};

const ADMIN = (process.env.DESK_ADMINS || vars.DESK_ADMINS || "").split(",")[0].trim().toLowerCase();
if (!ADMIN) throw new Error("Set DESK_ADMINS (see .dev.vars.example).");

const run = randomBytes(3).toString("hex");
const ME = `pairtest-${run}.testnet`;
const STRANGER = `stranger-${run}.testnet`;

async function call(base, method, route, token, body, extra = {}) {
  const res = await fetch(base + route, {
    method,
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}), ...extra },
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
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---- 0. a fresh board is unpaired and unreachable from the cloud
let r = await call(BOARD, "GET", "/v1/setup/cloud");
check("board starts unpaired", r.status === 200 && r.data.state === "unpaired" && r.data.linked === false, r.data.state);
const early = await call(CLOUD, "GET", "/v1/relay/health", mint(ME));
check("before pairing the cloud has no board for the account", early.status === 404 && early.data.error?.code === "no_board_paired");

// ---- 1. local setup: the board shows a code, the signed-in account claims it
r = await call(BOARD, "POST", "/v1/setup/cloud/pair");
check("board produces a pairing code", r.status === 200 && /^[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(r.data.code || ""), r.data.code);
const code = r.data.code;
r = await call(CLOUD, "POST", "/v1/pair/claim", mint(STRANGER), { code: "ZZZZ-ZZZZ" });
check("a wrong code is rejected", r.status === 404);
r = await call(CLOUD, "POST", "/v1/pair/claim", mint(ME), { code });
check("the account claims the code and gets an owner session back", r.status === 200 && r.data.is_owner === true && !!r.data.token, `device=${r.data.device?.id?.slice(0, 8)}`);
const device = r.data.device;
const ownerToken = r.data.token;
r = await call(CLOUD, "POST", "/v1/pair/claim", mint(STRANGER), { code });
check("a code can only be claimed once", r.status === 404);

// ---- 2. the board receives its token and dials out
let status;
for (let i = 0; i < 30; i++) {
  status = (await call(BOARD, "GET", "/v1/setup/cloud")).data;
  if (status.state === "online") break;
  await sleep(1500);
}
check("board paired and is online in the cloud", status?.state === "online" && status.linked && status.owner_account === ME, `state=${status?.state}`);

// ---- 3. from now on, only through the cloud (no board address involved)
r = await call(CLOUD, "GET", "/v1/devices", ownerToken);
check("the cloud lists the board as online", r.status === 200 && r.data.devices?.[0]?.online === true && r.data.devices[0].id === device.id);
r = await call(CLOUD, "GET", "/v1/relay/health", ownerToken);
check("owner reaches the board through the cloud relay", r.status === 200 && r.data.status === "healthy", `board=${r.data.board_id}`);
r = await call(CLOUD, "GET", "/v1/relay/budget/me", ownerToken);
check("relay path to the board's own API (not the cloud's) is used", r.status === 404 || r.status === 200, r.status); // /v1/budget is not a board route
r = await call(CLOUD, "GET", "/v1/budget/accounts", ownerToken);
check("owning a board grants no desk administration", r.status === 403 && r.data.error?.code === "admin_only", r.status);
r = await call(CLOUD, "PUT", `/v1/devices/${device.id}/demo`, ownerToken, { enabled: true });
check("a board owner cannot open their board to evaluators", r.status === 403, r.status);
r = await call(CLOUD, "PUT", `/v1/budget/accounts/${ME}`, mint(ADMIN), { allocated_usd: 0.05 });
check("an administrator funds the new owner", r.status === 200, r.status);
r = await call(CLOUD, "POST", "/v1/relay/chat", ownerToken, { messages: [{ role: "user", content: "Reply with the single word: ok" }], tier: "light" });
check("chat works end to end: cloud -> relay -> board -> AI gateway", r.status === 200 && r.data.ok === true, `${r.data.model} tier=${r.data.tier}`);

// ---- 4. isolation and local-only rules
r = await call(CLOUD, "GET", "/v1/relay/health", mint(STRANGER));
check("another account cannot reach the board", r.status === 404 && r.data.error?.code === "no_board_paired");
r = await call(CLOUD, "GET", "/v1/relay/health");
check("no session -> 401", r.status === 401);
r = await call(CLOUD, "GET", "/v1/relay/setup/cloud", ownerToken);
check("setup endpoints refuse requests that came through the cloud", r.status === 403, r.data.detail?.slice(0, 60));
r = await call(CLOUD, "POST", "/v1/relay/setup/cloud/pair", ownerToken);
check("pairing cannot be started remotely either", r.status === 403);
r = await call(BOARD, "POST", "/v1/setup/cloud/pair");
check("an already-paired board refuses to pair again", r.status === 409);
r = await call(CLOUD, "GET", `/v1/ownership/${ME}`, null, undefined, { "x-desk-service": vars.DESK_AUTH_SECRET });
check("the account is now an owner in the cloud", r.data.is_owner === true);
r = await call(CLOUD, "GET", `/v1/ownership/${STRANGER}`, null, undefined, { "x-desk-service": vars.DESK_AUTH_SECRET });
check("a stranger is not", r.data.is_owner === false);

r = await call(BOARD, "GET", "/v1/edge/files", mint(STRANGER, true));
check("the board itself refuses another account, even one claiming to be an owner", r.status === 403, r.status);
r = await call(BOARD, "GET", "/v1/edge/files", ownerToken);
check("the board accepts its own owner", r.status === 200, r.status);

// ---- 5. unpair from the cloud side: the board is cut off
r = await call(CLOUD, "DELETE", `/v1/devices/${device.id}`, mint(STRANGER));
check("a stranger cannot unpair it", r.status === 404);
r = await call(CLOUD, "DELETE", `/v1/devices/${device.id}`, ownerToken);
check("the owner unpairs it", r.status === 200);
await sleep(2500);
r = await call(CLOUD, "GET", "/v1/relay/health", ownerToken);
check("after unpairing the cloud can no longer reach it", r.status === 404);

// ---- 6. reset the board locally so it can be paired for real
r = await call(BOARD, "DELETE", "/v1/setup/cloud", ownerToken);
check("owner resets the board locally", r.status === 200 && r.data.state === "unpaired", r.data.state);

r = await call(BOARD, "GET", "/v1/pair/status");
check("the board has no owner left after unlinking (factory state)", r.data.near_owner === "" && r.data.paired === false, r.data.near_owner || "unowned");

await call(CLOUD, "PUT", `/v1/budget/accounts/${ME}`, mint(ADMIN), { allocated_usd: (await call(CLOUD, "GET", "/v1/budget/me", ownerToken)).data.spent_usd });

process.exit(failed ? 1 : 0);
