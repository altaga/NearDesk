import { DeviceRow, isOwnerAccount, listDevices, ownedDevice, pickDevice, requireDevice, unlinkDevice } from "../devices/service";
import { Env } from "../env";
import { HttpError, json } from "../http";
import { Router } from "../router";
import { requireSession } from "../session";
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

async function relay(env: Env, device: DeviceRow, req: Request, rest: string): Promise<Response> {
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
    return json({ devices: await listDevices(env, session.sub) });
  });

  /** Unpair a board. It must be paired again to be reachable. */
  router.delete("/v1/devices/:id", async (req, env, _ctx, { id }) => {
    const session = await requireSession(req, env);
    await unlinkDevice(env, session.sub, id);
    return json({ ok: true });
  });

  /** Whether an account owns a paired board. The web app uses it when issuing a session. */
  router.get("/v1/ownership/:account", async (_req, env, _ctx, { account }) => {
    return json({ is_owner: await isOwnerAccount(env, account.toLowerCase()) });
  });

  /** Everything under the board's own API, for the account's default board. */
  router.any("/v1/relay/*", async (req, env, _ctx, { rest }) => {
    const session = await requireSession(req, env);
    const device = await pickDevice(env, session.sub, req.headers.get("x-desk-device"));
    return relay(env, device, req, rest);
  });

  /** The same, for a specific board of the account. */
  router.any("/v1/devices/:id/relay/*", async (req, env, _ctx, { id, rest }) => {
    const session = await requireSession(req, env);
    return relay(env, await ownedDevice(env, session.sub, id), req, rest);
  });
}
