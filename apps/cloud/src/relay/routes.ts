import { DeviceRow, demoDevice, isOwnerAccount, listDemoDevices, listDevices, listSandboxDevices, ownedDevice, pickDevice, requireDevice, sandboxDevice, setDemo, setSandbox, unlinkDevice } from "../devices/service";
import { Env } from "../env";
import { HttpError, json } from "../http";
import { Router } from "../router";
import { Session, forbidJudge, forbidSandbox, isJudge, isSandbox, judgeMayCall, requireAdmin, requireSession, sandboxMayCall } from "../session";
import { FORWARD_REQUEST_HEADERS } from "./protocol";

const RETRY_STATUSES = new Set([502, 503]);
const RETRY_WAIT_MS = 1200;

const relayFor = (env: Env, deviceId: string) => env.RELAY.get(env.RELAY.idFromName(deviceId));
const safeToRetry = (method: string) => method === "GET" || method === "HEAD";

function requireUpgrade(req: Request): void {
  if (req.headers.get("upgrade")?.toLowerCase() !== "websocket") throw new HttpError(426, "websocket_required", "WebSocket required.");
}

function forwardHeaders(req: Request): Record<string, string> {
  const forward: Record<string, string> = {};
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = req.headers.get(name);
    if (value) forward[name] = value;
  }
  return forward;
}

function forwardToBoard(env: Env, device: DeviceRow, req: Request, rest: string): Promise<Response> {
  const search = new URL(req.url).search;
  return relayFor(env, device.id).fetch("https://relay/proxy", {
    method: req.method,
    body: safeToRetry(req.method) ? undefined : req.body,
    headers: {
      "x-path": `/v1/${rest}${search}`,
      "x-forward-headers": JSON.stringify(forwardHeaders(req)),
    },
  });
}

async function relay(env: Env, device: DeviceRow, req: Request, rest: string, session?: Session): Promise<Response> {
  if (session && isJudge(session)) {
    if (!device.demo) throw new HttpError(404, "no_demo_board", "No demo board is open to evaluators right now.");
    if (!judgeMayCall(req.method, rest)) throw new HttpError(403, "judge_readonly", "Evaluator sessions are read-only.");
  }
  if (session && isSandbox(session)) {
    if (!device.sandbox) throw new HttpError(404, "no_sandbox_board", "No sandbox board is open to visitors right now.");
    if (!sandboxMayCall(rest)) throw new HttpError(403, "sandbox_forbidden", "The sandbox board refuses this route.");
  }
  if (!device.remote_enabled) throw new HttpError(423, "remote_disabled", "Remote access is disabled for this board.");
  const first = await forwardToBoard(env, device, req, rest);
  if (!safeToRetry(req.method) || !RETRY_STATUSES.has(first.status)) return first;
  await first.body?.cancel().catch(() => undefined);
  await new Promise((resolve) => setTimeout(resolve, RETRY_WAIT_MS));
  return forwardToBoard(env, device, req, rest);
}

export function relayRoutes(router: Router<Env>): void {
  /** The board dials in here with its device token and keeps the socket open. */
  router.get("/v1/agent/connect", async (req, env) => {
    requireUpgrade(req);
    const device = await requireDevice(req, env);
    return relayFor(env, device.id).fetch("https://relay/agent", {
      headers: { upgrade: "websocket", "x-device-id": device.id },
    });
  });

  /** The operator's boards and whether each is online. */
  router.get("/v1/devices", async (req, env) => {
    const session = await requireSession(req, env);
    const devices = isJudge(session) ? await listDemoDevices(env) : isSandbox(session) ? await listSandboxDevices(env) : await listDevices(env, session.sub);
    return json({ devices });
  });

  /** Unpair a board. It must be paired again to be reachable. */
  router.delete("/v1/devices/:id", async (req, env, _ctx, { id }) => {
    const session = await requireSession(req, env);
    forbidJudge(session);
    forbidSandbox(session);
    await unlinkDevice(env, session.sub, id);
    return json({ ok: true });
  });

  /** A desk administrator opens or closes one of their own boards to read-only evaluators (/judging). */
  router.put("/v1/devices/:id/demo", async (req, env, _ctx, { id }) => {
    const admin = await requireAdmin(req, env);
    let body: { enabled?: unknown } = {};
    try {
      body = await req.json();
    } catch {
      /* rejected below */
    }
    if (typeof body.enabled !== "boolean") throw new HttpError(422, "missing_field", "enabled (true or false) is required.");
    return json({ device: await setDemo(env, admin.sub, id, body.enabled) });
  });

  /** A desk administrator turns one of their own boards into the throwaway board behind /judges. */
  router.put("/v1/devices/:id/sandbox", async (req, env, _ctx, { id }) => {
    const admin = await requireAdmin(req, env);
    let body: { enabled?: unknown } = {};
    try {
      body = await req.json();
    } catch {
      /* rejected below */
    }
    if (typeof body.enabled !== "boolean") throw new HttpError(422, "missing_field", "enabled (true or false) is required.");
    return json({ device: await setSandbox(env, admin.sub, id, body.enabled) });
  });

  /** Whether an account owns a paired board. Server-to-server only (desk verify BFF). */
  router.get("/v1/ownership/:account", async (req, env, _ctx, { account }) => {
    const { requireServiceSecret } = await import("../auth/nonce");
    await requireServiceSecret(req, env);
    return json({ is_owner: await isOwnerAccount(env, account.toLowerCase()) });
  });

  /** Everything under the board's own API, for the account's default board. */
  router.any("/v1/relay/*", async (req, env, _ctx, { rest }) => {
    const session = await requireSession(req, env);
    const requested = req.headers.get("x-desk-device");
    const device = isJudge(session)
      ? await demoDevice(env, requested)
      : isSandbox(session)
      ? await sandboxDevice(env, requested)
      : await pickDevice(env, session.sub, requested);
    return relay(env, device, req, rest, session);
  });

  /** The same, for a specific board of the account. */
  router.any("/v1/devices/:id/relay/*", async (req, env, _ctx, { id, rest }) => {
    const session = await requireSession(req, env);
    const device = isJudge(session)
      ? await demoDevice(env, id)
      : isSandbox(session)
      ? await sandboxDevice(env, id)
      : await ownedDevice(env, session.sub, id);
    return relay(env, device, req, rest, session);
  });
}
