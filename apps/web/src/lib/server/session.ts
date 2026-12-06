/**
 * Shared helpers for the operator session server functions.
 *
 * The session token format must match the one the desk API issues
 * (`apps/api/app/auth/session.py`): `payload_b64.hmac_b64`, HMAC-SHA256 over
 * the payload with DESK_AUTH_SECRET. Both sides accept each other's tokens.
 */

import { createHmac, randomBytes, timingSafeEqual } from "crypto";

export const SESSION_TTL_SECONDS = 86400;
export const CHALLENGE_TTL_SECONDS = 300;

/**
 * NEP-413 recipient (the "audience" of the signed payload).
 *
 * The server decides this value and the client must use it verbatim. It is
 * what stops a signature produced for another dapp from being replayed here.
 */
export const AUTH_RECIPIENT = "neardesk-auth";

const INSECURE_SECRETS = new Set([
  "",
  "neardesk_local_secret",
  "neardesk_operator_secret_change_me",
]);

/**
 * The HMAC secret behind every session and challenge.
 *
 * Fails closed: a missing, default or short secret would let anyone who can
 * read the public repo forge an operator session, so it is refused outright.
 */
export function authSecret(): string {
  const secret = process.env.DESK_AUTH_SECRET || "";
  if (INSECURE_SECRETS.has(secret) || secret.length < 16) {
    throw new Error("DESK_AUTH_SECRET is missing or insecure. Refusing to issue or verify sessions.");
  }
  return secret;
}

/**
 * The secret behind /judges sessions. It is NOT the desk secret: the throwaway board holds only this one, so
 * someone with a shell there can never mint an operator session. Null means /judges is off.
 */
export function sandboxSecret(): string | null {
  const secret = process.env.SANDBOX_AUTH_SECRET || "";
  if (INSECURE_SECRETS.has(secret) || secret.length < 16 || secret === process.env.DESK_AUTH_SECRET) return null;
  return secret;
}

/** The NEAR network this desk is bound to. The client does not choose it. */
export function deskNetwork(): "testnet" | "mainnet" {
  return process.env.NEAR_NETWORK === "mainnet" ? "mainnet" : "testnet";
}

/**
 * Tag that binds a challenge to this server: HMAC over everything the server
 * issued. Without it the verify endpoint could not tell a challenge it issued
 * from one the client invented.
 */
export function challengeTag(params: {
  nonce: string;
  signNonce: string;
  timestamp: number;
}): string {
  return createHmac("sha256", authSecret())
    .update(`neardesk-challenge-v1|${params.nonce}|${params.signNonce}|${params.timestamp}|${AUTH_RECIPIENT}`)
    .digest("base64url");
}

export function challengeTagValid(
  params: { nonce: string; signNonce: string; timestamp: number },
  tag: string
): boolean {
  if (!tag) return false;
  const expected = Buffer.from(challengeTag(params));
  const provided = Buffer.from(tag);
  return expected.length === provided.length && timingSafeEqual(expected, provided);
}

function b64e(raw: Buffer): string {
  return raw.toString("base64url").replace(/=+$/, "");
}

export interface SessionPayload {
  sub: string;
  pk: string;
  role: string;
  is_owner: boolean;
  network: string;
  iat: number;
  exp: number;
}

export const SANDBOX_ROLE = "judge_sandbox";
const KNOWN_ROLES = new Set(["operator_owner", "guest_fenced", "judge_readonly", SANDBOX_ROLE]);
const JUDGE_ROLE = "judge_readonly";

/** The key a role is signed with: sandbox sessions use their own, everything else the desk secret. */
function secretForRole(role: string): string | null {
  return role === SANDBOX_ROLE ? sandboxSecret() : authSecret();
}

/**
 * Serialize the payload exactly like the Python side does.
 *
 * `apps/api/app/auth/session.py` uses
 * `json.dumps(payload, separators=(",", ":"), sort_keys=True)`, so the bytes
 * must have sorted keys and no whitespace. If this drifts, the two sides
 * compute different HMACs and reject each other's tokens.
 */
function canonicalPayload(payload: SessionPayload): string {
  const sorted: Record<string, unknown> = {};
  for (const key of Object.keys(payload).sort()) {
    sorted[key] = (payload as unknown as Record<string, unknown>)[key];
  }
  return JSON.stringify(sorted);
}

/** Mint a signed operator session. */
export function issueSessionToken(params: {
  accountId: string;
  publicKey: string;
  role?: string;
  isOwner?: boolean;
  network?: string;
  ttlSeconds?: number;
}): string {
  const now = Math.floor(Date.now() / 1000);
  const payload: SessionPayload = {
    sub: params.accountId,
    pk: params.publicKey,
    role: params.role ?? "guest_fenced",
    is_owner: params.isOwner ?? false,
    network: params.network ?? "testnet",
    iat: now,
    exp: now + (params.ttlSeconds ?? SESSION_TTL_SECONDS),
  };
  const body = b64e(Buffer.from(canonicalPayload(payload), "utf8"));
  const secret = secretForRole(payload.role);
  if (!secret) throw new Error("The secret for this session role is missing or insecure.");
  const sig = b64e(createHmac("sha256", secret).update(body).digest());
  return `${body}.${sig}`;
}

/** Validate a session token. Returns null when forged, tampered or expired. */
export function verifySessionToken(token: string): SessionPayload | null {
  if (!token || !token.includes(".")) return null;
  const [body, sig] = token.split(".");
  if (!body || !sig) return null;

  // The role picks the key, so a sandbox token only verifies with the sandbox secret and any other role only
  // with the desk secret. The role is read before the signature only to choose the key; it is checked after.
  let claimedRole = "";
  try {
    claimedRole = String(JSON.parse(Buffer.from(body, "base64url").toString("utf8"))?.role || "");
  } catch {
    return null;
  }
  const secret = secretForRole(claimedRole);
  if (!secret) return null;
  const expected = createHmac("sha256", secret).update(body).digest();
  let provided: Buffer;
  try {
    provided = Buffer.from(sig, "base64url");
  } catch {
    return null;
  }
  if (provided.length !== expected.length) return null;
  if (!timingSafeEqual(expected, provided)) {
    return null;
  }

  try {
    const payload = JSON.parse(
      Buffer.from(body, "base64url").toString("utf8")
    ) as SessionPayload;
    if (!payload?.sub) return null;
    if (Number(payload.exp) < Math.floor(Date.now() / 1000)) return null;
    if (!KNOWN_ROLES.has(String(payload.role || ""))) return null;
    if (payload.role === JUDGE_ROLE) payload.is_owner = false;
    if (payload.role === SANDBOX_ROLE) payload.is_owner = true;
    return payload;
  } catch {
    return null;
  }
}

/**
 * The challenge text the operator signs.
 *
 * It is reconstructible by the server from the data it issued (nonce +
 * timestamp), and nothing else. That matters: the verify endpoint must
 * rebuild the *exact* bytes the wallet signed, otherwise a client could
 * hand over a signature of anything it liked.
 *
 * The account id is deliberately NOT part of the message. The wallet does not
 * reveal which account it is until the sign-in popup is answered, and the
 * security does not depend on it: the signature proves control of a private
 * key, and the chain check proves that key belongs to the account being
 * claimed. Binding the account here would only cost an extra popup.
 */
export function buildChallengeMessage(params: {
  nonce: string;
  timestamp: number;
}): string {
  return (
    `NearDesk Sovereign Auth\n` +
    `Nonce: ${params.nonce}\n` +
    `Timestamp: ${params.timestamp}`
  );
}

export function randomNonce(bytes = 16): string {
  return randomBytes(bytes).toString("hex");
}

export function randomSignNonce(): string {
  return randomBytes(32).toString("base64");
}

/**
 * Best-effort single-use registry for auth nonces.
 *
 * A serverless instance can be recycled at any moment, so this is a guard,
 * not a guarantee; the signature itself is bound to the nonce and the TTL.
 */
const usedNonces = new Map<string, number>();
const USED_NONCE_TTL_MS = CHALLENGE_TTL_SECONDS * 1000;

export function consumeNonce(nonce: string): boolean {
  const now = Date.now();
  usedNonces.forEach((ts, key) => {
    if (now - ts > USED_NONCE_TTL_MS) usedNonces.delete(key);
  });
  if (usedNonces.has(nonce)) return false;
  usedNonces.set(nonce, now);
  return true;
}
