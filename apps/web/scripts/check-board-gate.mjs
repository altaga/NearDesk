// The desk must go quiet while a board is offline, and wake up when it returns.
// Run: npm run test:board-gate
import assert from "node:assert/strict";
import { createBoardGate } from "../src/lib/boardGate.ts";

const json = (status, body) => new Response(JSON.stringify(body), { status });
const offline = () => json(503, { error: { code: "board_offline" } });
const fine = () => json(200, { ok: true });

function desk() {
  const state = { t: 0, sent: 0, answer: offline };
  const through = createBoardGate(() => state.t);
  state.call = (path, method = "GET") =>
    through(path, method, async () => {
      state.sent += 1;
      return state.answer();
    });
  return state;
}

const PANELS = ["/v1/telemetry", "/v1/approvals", "/v1/near/account"];

// A 35 s reboot with three reads every 4 s: a handful of requests instead of dozens, all still refused.
{
  const d = desk();
  for (d.t = 0; d.t < 36000; d.t += 4000) {
    const answers = await Promise.all(PANELS.map((p) => d.call(p)));
    for (const res of answers) {
      assert.equal(res.status, 503);
      assert.equal((await res.json()).error.code, "board_offline");
    }
  }
  assert.ok(d.sent <= 6, `sent ${d.sent}`);
}

// A long outage settles at one probe a minute.
{
  const d = desk();
  for (d.t = 0; d.t < 600000; d.t += 4000) await d.call("/v1/telemetry");
  d.sent = 0;
  for (; d.t < 1200000; d.t += 4000) await d.call("/v1/telemetry");
  assert.ok(d.sent <= 10, `sent ${d.sent}`);
}

// Only one probe is in flight at a time.
{
  const d = desk();
  await d.call("/v1/telemetry");
  d.t = 6000;
  d.sent = 0;
  await Promise.all(PANELS.map((p) => d.call(p)));
  assert.equal(d.sent, 1);
}

// A successful probe reopens everything.
{
  const d = desk();
  await d.call("/v1/telemetry");
  d.t = 6000;
  d.answer = fine;
  assert.equal((await d.call("/v1/telemetry")).status, 200);
  d.sent = 0;
  await Promise.all(PANELS.map((p) => d.call(p)));
  assert.equal(d.sent, 3);
}

// Writes and routes that do not go to the board are never held back.
{
  const d = desk();
  await d.call("/v1/telemetry");
  d.sent = 0;
  await d.call("/v1/chat/sessions/abc/messages", "POST");
  for (const p of ["/v1/auth/wallet/session", "/v1/budget", "/v1/budget/me", "/v1/registry", "/v1/cloud/devices"]) await d.call(p);
  assert.equal(d.sent, 6);
}

// The cloud reporting the board back online lifts the delay at once.
{
  const d = desk();
  const devices = (online) => () => json(200, { devices: [{ online }] });
  await d.call("/v1/telemetry");
  d.answer = devices(false);
  await d.call("/v1/cloud/devices");
  d.answer = devices(true);
  const list = await d.call("/v1/cloud/devices");
  assert.equal((await list.json()).devices.length, 1); // the caller can still read the body
  d.answer = fine;
  assert.equal((await d.call("/v1/telemetry")).status, 200);
}

// Other failures are not "the board is off".
{
  const d = desk();
  d.answer = () => json(503, { error: { code: "CLOUD_NOT_CONFIGURED" } });
  await d.call("/v1/telemetry");
  await d.call("/v1/telemetry");
  assert.equal(d.sent, 2);
}

console.log("board gate ok");
