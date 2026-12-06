/**
 * Operator sessions.
 *
 * Same token the desk web app and the board issue and check
 * (`payload_b64url.hmac_b64url`, HMAC-SHA256 over the payload, canonical JSON
 * with sorted keys). The Worker only *verifies* them: who the caller is, and
 * whether they own the board, comes from a signed claim, never from a header
 * the caller can type.
 */

import { Env, nowSec } from "./env";
import { HttpError, bearer } from "./http";

export interface Session {
  sub: string;
  pk: string;
  role: string;
  is_owner: boolean;
  network: string;
  exp: number;
}

const INSECURE = new Set(["", "neardesk_local_secret", "neardesk_operator_secret_change_me"]);

function b64urlToBytes(value: string): Uint8Array {
  const padded = value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (value.length % 4)) % 4);
  const bin = atob(padded);
  return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}

async function hmac(secret: string, data: string): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, [
    "sign",
  ]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(data)));
}

function equal(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

/**
 * The /judges desk: a full session on a throwaway board. It is signed with its OWN secret, which is the
 * only one that board holds, so someone with a shell there can never mint an operator session.
 */
export const SANDBOX_ROLE = "judge_sandbox";
const KNOWN_ROLES = new Set(["operator_owner", "guest_fenced", "judge_readonly", SANDBOX_ROLE]);

function secretFor(env: Env, role: string): string {
  return role === SANDBOX_ROLE ? env.SANDBOX_AUTH_SECRET || "" : env.DESK_AUTH_SECRET || "";
}

export async function verifySession(env: Env, token: string): Promise<Session | null> {
  const mainSecret = env.DESK_AUTH_SECRET || "";
  // Fail closed: a missing, default or short secret would make every token forgeable.
  if (INSECURE.has(mainSecret) || mainSecret.length < 16) throw new HttpError(503, "gateway_unconfigured", "DESK_AUTH_SECRET is not set.");
  const [body, sig] = token.split(".");
  if (!body || !sig) return null;
  try {
    const payload = JSON.parse(new TextDecoder().decode(b64urlToBytes(body))) as Session;
    // The role picks the key, so a sandbox token only verifies with the sandbox secret and any other role only
    // with the desk secret. A sandbox secret that is missing or weak simply turns /judges off.
    const secret = secretFor(env, String(payload?.role || ""));
    if (INSECURE.has(secret) || secret.length < 16) return null;
    if (!equal(await hmac(secret, body), b64urlToBytes(sig))) return null;
    if (!payload?.sub || Number(payload.exp) < nowSec()) return null;
    if (!KNOWN_ROLES.has(String(payload.role || ""))) return null;
    // Evaluators are never owners, even if a mistyped mint set the flag.
    if (payload.role === JUDGE_ROLE) payload.is_owner = false;
    // The sandbox visitor owns the throwaway board and nothing else.
    if (payload.role === SANDBOX_ROLE) payload.is_owner = true;
    return payload;
  } catch {
    return null;
  }
}

export async function requireSession(req: Request, env: Env): Promise<Session> {
  const token = bearer(req);
  if (!token) throw new HttpError(401, "missing_session", "Missing operator session token.");
  const session = await verifySession(env, token);
  if (!session) throw new HttpError(401, "invalid_session", "Invalid or expired operator session.");
  return session;
}

/** Role of the evaluator session minted by the desk's /judging path: read-only, on demo boards only. */
export const JUDGE_ROLE = "judge_readonly";
export const isJudge = (session: Session): boolean => session.role === JUDGE_ROLE;
export const isSandbox = (session: Session): boolean => session.role === SANDBOX_ROLE;

/** The sandbox visitor does everything on the throwaway board, and nothing desk-wide or on any other board. */
export function forbidSandbox(session: Session): void {
  if (isSandbox(session)) throw new HttpError(403, "sandbox_only", "Sandbox sessions only work on the sandbox board.");
}

/** Everything except the board's own setup routes. The sandbox board is disposable and holds nothing of value. */
export function sandboxMayCall(rest: string): boolean {
  return !/^setup(\/|$)/.test(rest) && !rest.includes("..");
}

/** Judges look and ask; they never pair, unpair or configure anything. */
export function forbidJudge(session: Session): void {
  if (isJudge(session)) throw new HttpError(403, "judge_readonly", "Evaluator sessions are read-only.");
}

/**
 * What a judge may send to a board: reads, and starting a chat. Everything else (files, jobs,
 * approvals, terminal, swaps) is refused here and again by the board itself.
 */
export function judgeMayCall(method: string, rest: string): boolean {
  const m = method.toUpperCase();
  if (m === "GET" || m === "HEAD") return true;
  if (m !== "POST") return false;
  return rest === "chat/sessions" || /^chat\/sessions\/[A-Za-z0-9_-]{4,64}\/messages$/.test(rest);
}

/** Desk administrator: named in DESK_ADMINS. Nothing in the session itself can grant this. */
export function isDeskAdmin(env: Env, session: Session): boolean {
  if (isJudge(session) || isSandbox(session)) return false;
  const account = session.sub.trim().toLowerCase();
  return (env.DESK_ADMINS || "")
    .split(",")
    .map((entry) => entry.trim().toLowerCase())
    .filter(Boolean)
    .includes(account);
}

export async function requireAdmin(req: Request, env: Env): Promise<Session> {
  const session = await requireSession(req, env);
  if (!isDeskAdmin(env, session)) {
    throw new HttpError(403, "admin_only", "Only a desk administrator can do this.");
  }
  return session;
}

function bytesToB64url(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Mint a session in the exact format the web app and the boards verify (sorted keys, no spaces). */
export async function issueSession(
  env: Env,
  params: { sub: string; pk: string; role: string; is_owner: boolean; network: string }
): Promise<string> {
  const secret = env.DESK_AUTH_SECRET || "";
  if (INSECURE.has(secret) || secret.length < 16) throw new HttpError(503, "gateway_unconfigured", "DESK_AUTH_SECRET is not set.");
  const now = nowSec();
  const payload = { exp: now + 86400, iat: now, is_owner: params.is_owner, network: params.network, pk: params.pk, role: params.role, sub: params.sub };
  const body = bytesToB64url(new TextEncoder().encode(JSON.stringify(payload)));
  return `${body}.${bytesToB64url(await hmac(secret, body))}`;
}
