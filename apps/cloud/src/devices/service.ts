import { sha256Hex } from "../crypto";
import { Env, nowSec } from "../env";
import { HttpError, bearer } from "../http";

export type DeviceRow = {
  id: string;
  owner_account: string;
  name: string;
  board_id: string | null;
  hostname: string | null;
  token_hash: string | null;
  remote_enabled: number;
  demo: number;
  sandbox: number;
  connected_at: number | null;
  disconnected_at: number | null;
  created_at: number;
};

export type DeviceView = {
  id: string;
  name: string;
  board_id: string | null;
  hostname: string | null;
  owner_account: string;
  online: boolean;
  remote_enabled: boolean;
  demo: boolean;
  sandbox: boolean;
  last_seen: number | null;
  created_at: number;
};

export function deviceView(row: DeviceRow): DeviceView {
  const online = row.connected_at != null && (row.disconnected_at == null || row.connected_at > row.disconnected_at);
  return {
    id: row.id,
    name: row.name,
    board_id: row.board_id,
    hostname: row.hostname,
    owner_account: row.owner_account,
    online,
    remote_enabled: !!row.remote_enabled,
    demo: !!row.demo,
    sandbox: !!row.sandbox,
    last_seen: (online ? row.connected_at : row.disconnected_at) ?? null,
    created_at: row.created_at,
  };
}

/** A board authenticates with its device token (bearer). Only the hash is stored. */
export async function requireDevice(req: Request, env: Env): Promise<DeviceRow> {
  const token = bearer(req);
  if (!token) throw new HttpError(401, "missing_token", "Missing device token.");
  const row = await env.DB.prepare("SELECT * FROM devices WHERE token_hash = ?1")
    .bind(await sha256Hex(token))
    .first<DeviceRow>();
  if (!row) throw new HttpError(401, "invalid_token", "Unknown device token. Pair the board again.");
  return row;
}

export async function ownedDevice(env: Env, account: string, id: string): Promise<DeviceRow> {
  const row = await env.DB.prepare("SELECT * FROM devices WHERE id = ?1 AND owner_account = ?2").bind(id, account).first<DeviceRow>();
  if (!row) throw new HttpError(404, "device_not_found", "No such board on this account.");
  return row;
}

/** Boards their owners opened to evaluators. Never includes who owns them beyond the public view. */
export async function listDemoDevices(env: Env): Promise<DeviceView[]> {
  const { results } = await env.DB.prepare("SELECT * FROM devices WHERE demo = 1 ORDER BY created_at").all<DeviceRow>();
  // Strip owner_account: evaluators must not learn the operator's wallet from the demo list.
  return results.map((row) => ({ ...deviceView(row), owner_account: "" }));
}

export async function demoDevice(env: Env, requested: string | null): Promise<DeviceRow> {
  const row = requested
    ? await env.DB.prepare("SELECT * FROM devices WHERE id = ?1 AND demo = 1").bind(requested).first<DeviceRow>()
    : await env.DB.prepare("SELECT * FROM devices WHERE demo = 1 ORDER BY COALESCE(connected_at, 0) DESC, created_at DESC LIMIT 1").first<DeviceRow>();
  if (!row) throw new HttpError(404, "no_demo_board", "No demo board is open to evaluators right now.");
  return row;
}

/** The throwaway boards behind /judges. Owner stripped, like the demo list. */
export async function listSandboxDevices(env: Env): Promise<DeviceView[]> {
  const { results } = await env.DB.prepare("SELECT * FROM devices WHERE sandbox = 1 ORDER BY created_at").all<DeviceRow>();
  return results.map((row) => ({ ...deviceView(row), owner_account: "" }));
}

export async function sandboxDevice(env: Env, requested: string | null): Promise<DeviceRow> {
  const row = requested
    ? await env.DB.prepare("SELECT * FROM devices WHERE id = ?1 AND sandbox = 1").bind(requested).first<DeviceRow>()
    : await env.DB.prepare("SELECT * FROM devices WHERE sandbox = 1 ORDER BY COALESCE(connected_at, 0) DESC, created_at DESC LIMIT 1").first<DeviceRow>();
  if (!row) throw new HttpError(404, "no_sandbox_board", "No sandbox board is open to visitors right now.");
  return row;
}

/** A desk administrator turns one of their own boards into the /judges sandbox (or back). Never both that and a demo board. */
export async function setSandbox(env: Env, account: string, id: string, enabled: boolean): Promise<DeviceView> {
  const device = await ownedDevice(env, account, id);
  await env.DB.prepare("UPDATE devices SET sandbox = ?2, demo = CASE WHEN ?2 = 1 THEN 0 ELSE demo END WHERE id = ?1")
    .bind(device.id, enabled ? 1 : 0)
    .run();
  return deviceView({ ...device, sandbox: enabled ? 1 : 0, demo: enabled ? 0 : device.demo });
}

/** The owner opens or closes one of their boards to evaluators. */
export async function setDemo(env: Env, account: string, id: string, enabled: boolean): Promise<DeviceView> {
  const device = await ownedDevice(env, account, id);
  await env.DB.prepare("UPDATE devices SET demo = ?2 WHERE id = ?1 AND sandbox = 0").bind(device.id, enabled ? 1 : 0).run();
  return deviceView({ ...device, demo: enabled ? 1 : 0 });
}

export async function listDevices(env: Env, account: string): Promise<DeviceView[]> {
  const { results } = await env.DB.prepare("SELECT * FROM devices WHERE owner_account = ?1 ORDER BY created_at").bind(account).all<DeviceRow>();
  return results.map(deviceView);
}

/** The board the request is for: the one named, else the account's most recently connected. */
export async function pickDevice(env: Env, account: string, requested: string | null): Promise<DeviceRow> {
  if (requested) return ownedDevice(env, account, requested);
  const row = await env.DB.prepare(
    "SELECT * FROM devices WHERE owner_account = ?1 ORDER BY COALESCE(connected_at, 0) DESC, created_at DESC LIMIT 1"
  )
    .bind(account)
    .first<DeviceRow>();
  if (!row) throw new HttpError(404, "no_board_paired", "No board is paired to this account yet. Pair one from the setup wizard.");
  return row;
}

export async function isOwnerAccount(env: Env, account: string): Promise<boolean> {
  const row = await env.DB.prepare("SELECT 1 AS ok FROM devices WHERE owner_account = ?1 LIMIT 1").bind(account).first();
  return !!row;
}

export async function markPresence(env: Env, deviceId: string, online: boolean, at: number): Promise<void> {
  await env.DB.prepare(
    online ? "UPDATE devices SET connected_at = ?2 WHERE id = ?1" : "UPDATE devices SET disconnected_at = ?2 WHERE id = ?1"
  )
    .bind(deviceId, at)
    .run();
}

export async function markHello(env: Env, deviceId: string, meta: { hostname: string | null; boardId: string | null }): Promise<void> {
  await env.DB.prepare("UPDATE devices SET hostname = COALESCE(?2, hostname), board_id = COALESCE(?3, board_id) WHERE id = ?1")
    .bind(deviceId, meta.hostname, meta.boardId)
    .run();
}

export async function unlinkDevice(env: Env, account: string, id: string): Promise<void> {
  const device = await ownedDevice(env, account, id);
  await env.DB.prepare("DELETE FROM devices WHERE id = ?1").bind(device.id).run();
  // Drop the socket too: the old token no longer authenticates, but a live socket should not outlive it.
  await env.RELAY.get(env.RELAY.idFromName(device.id)).fetch("https://relay/kick").catch(() => undefined);
}

export { nowSec };
