/**
 * Pairing: how a board becomes reachable from anywhere after a one-time local setup.
 *
 *  1. The board asks for a short code (`start`) and shows it during local setup.
 *  2. The signed-in operator claims it (`claim`): the board is bound to their NEAR account.
 *  3. The board polls (`poll`) and receives its device token exactly once.
 *
 * From then on the board only dials out to the relay with that token.
 */

import { randomToken, sha256Hex } from "../crypto";
import { DeviceRow, deviceView } from "../devices/service";
import { Env, nowSec } from "../env";
import { HttpError } from "../http";
import { Session, issueSession } from "../session";

const CODE_TTL_SEC = 10 * 60;
const CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

function newCode(): string {
  const chars = [...crypto.getRandomValues(new Uint8Array(8))].map((b) => CODE_ALPHABET[b % CODE_ALPHABET.length]);
  return `${chars.slice(0, 4).join("")}-${chars.slice(4).join("")}`;
}

export const normalizeCode = (code: string) =>
  code.toUpperCase().replace(/[^A-Z0-9]/g, "").replace(/^(.{4})(.{4})$/, "$1-$2");

const clean = (value: string, max: number, fallback: string) => (value || fallback).replace(/[^\w .@-]/g, "").slice(0, max) || fallback;

export async function startPairing(env: Env, name: string, hostname: string, boardId: string) {
  await env.DB.prepare("DELETE FROM pair_codes WHERE expires_at < ?1").bind(nowSec()).run();
  const code = newCode();
  const pollToken = randomToken();
  await env.DB.prepare("INSERT INTO pair_codes (code, poll_hash, name, hostname, board_id, expires_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)")
    .bind(code, await sha256Hex(pollToken), clean(name, 80, "Jetson"), clean(hostname, 80, ""), clean(boardId, 40, ""), nowSec() + CODE_TTL_SEC)
    .run();
  return { code, poll_token: pollToken, expires_in: CODE_TTL_SEC };
}

/** The signed-in operator takes the board that is showing the code. */
export async function claimCode(env: Env, session: Session, code: string) {
  const row = await env.DB.prepare("SELECT * FROM pair_codes WHERE code = ?1")
    .bind(normalizeCode(code))
    .first<{ code: string; name: string; hostname: string | null; board_id: string | null; expires_at: number; device_id: string | null }>();
  if (!row || row.expires_at < nowSec() || row.device_id) throw new HttpError(404, "pair_code_invalid", "That pairing code is invalid or expired.");

  const id = crypto.randomUUID();
  const created = nowSec();
  await env.DB.batch([
    env.DB.prepare("INSERT INTO devices (id, owner_account, name, board_id, hostname, created_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)").bind(
      id,
      session.sub,
      row.name,
      row.board_id,
      row.hostname,
      created
    ),
    env.DB.prepare("UPDATE pair_codes SET device_id = ?1 WHERE code = ?2").bind(id, row.code),
  ]);

  const device: DeviceRow = {
    id,
    owner_account: session.sub,
    name: row.name,
    board_id: row.board_id,
    hostname: row.hostname,
    token_hash: null,
    remote_enabled: 1,
    demo: 0,
    sandbox: 0,
    connected_at: null,
    disconnected_at: null,
    created_at: created,
  };
  // The account now owns a board: hand back a session that says so, so the
  // operator does not have to sign in again to act as the owner.
  const token = await issueSession(env, {
    sub: session.sub,
    pk: session.pk,
    role: "operator_owner",
    is_owner: true,
    network: session.network || "testnet",
  });
  return { device: deviceView(device), token, role: "operator_owner", is_owner: true };
}

export async function pollPairing(env: Env, pollToken: string) {
  const row = await env.DB.prepare("SELECT code, expires_at, device_id FROM pair_codes WHERE poll_hash = ?1")
    .bind(await sha256Hex(pollToken))
    .first<{ code: string; expires_at: number; device_id: string | null }>();
  if (!row) throw new HttpError(404, "pairing_unknown", "Unknown pairing request.");
  if (!row.device_id) {
    if (row.expires_at < nowSec()) throw new HttpError(410, "pair_code_expired", "The pairing code expired before it was claimed.");
    return { status: "pending" as const };
  }
  // Issue the device token exactly once. Concurrent polls must not overwrite
  // an already-delivered hash (the board would keep the first token and lock out).
  const device = await env.DB.prepare("SELECT owner_account, token_hash FROM devices WHERE id = ?1")
    .bind(row.device_id)
    .first<{ owner_account: string; token_hash: string | null }>();
  if (!device) throw new HttpError(410, "device_missing", "Paired device record is gone.");
  if (device.token_hash) {
    await env.DB.prepare("DELETE FROM pair_codes WHERE code = ?1").bind(row.code).run();
    throw new HttpError(410, "token_already_issued", "Device token was already delivered. Re-pair the board.");
  }
  const deviceToken = randomToken();
  const tokenHash = await sha256Hex(deviceToken);
  const issued = await env.DB.prepare("UPDATE devices SET token_hash = ?1 WHERE id = ?2 AND token_hash IS NULL")
    .bind(tokenHash, row.device_id)
    .run();
  if ((issued.meta.changes ?? 0) !== 1) {
    await env.DB.prepare("DELETE FROM pair_codes WHERE code = ?1").bind(row.code).run();
    throw new HttpError(410, "token_already_issued", "Device token was already delivered. Re-pair the board.");
  }
  await env.DB.prepare("DELETE FROM pair_codes WHERE code = ?1").bind(row.code).run();
  return { status: "paired" as const, device_id: row.device_id, device_token: deviceToken, owner_account: device.owner_account ?? "" };
}
