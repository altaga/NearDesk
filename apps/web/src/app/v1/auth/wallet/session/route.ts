import { NextResponse } from "next/server";
import { issueSessionToken, verifySessionToken } from "../../../../../lib/server/session";
import {
  clearSessionCookie,
  readSessionCookie,
  requireDeskClientHeader,
  sessionTokenFromCookie,
  setSessionCookie,
  SESSION_COOKIE_MAX_AGE,
} from "../../../../../lib/server/sessionCookie";

/** Short-lived Bearer for cross-origin local board setup only — never echo the cookie. */
const SETUP_BEARER_TTL_SECONDS = 120;

export const dynamic = "force-dynamic";

/**
 * GET /v1/auth/wallet/session
 *
 * Tells the browser whether the HttpOnly session cookie (or Bearer) is still
 * a valid operator session. Runs in the desk BFF so a dead board relay does
 * not look like an expired login.
 */
export async function GET(req: Request) {
  const token = sessionTokenFromCookie(req);

  if (!token) {
    return NextResponse.json(
      { detail: "Missing operator session token." },
      { status: 401 }
    );
  }

  const payload = verifySessionToken(token);
  if (!payload) {
    const res = NextResponse.json(
      { detail: "Invalid or expired operator session." },
      { status: 401 }
    );
    clearSessionCookie(res);
    return res;
  }

  return NextResponse.json({
    authenticated: true,
    account_id: payload.sub,
    public_key: payload.pk,
    role: payload.role,
    is_owner: payload.is_owner,
    network: payload.network,
    expires_at: payload.exp,
  });
}

/**
 * PUT /v1/auth/wallet/session
 *
 * After pairing, the cloud re-issues a session that claims ownership. The
 * browser must not keep that token in JS storage: it posts it here once so
 * the BFF can rotate the HttpOnly cookie.
 */
export async function PUT(req: Request) {
  const csrf = requireDeskClientHeader(req);
  if (csrf) return csrf;
  let body: { token?: string };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON." }, { status: 400 });
  }
  const token = typeof body.token === "string" ? body.token.trim() : "";
  if (!token) {
    return NextResponse.json({ detail: "token is required." }, { status: 422 });
  }
  const payload = verifySessionToken(token);
  if (!payload) {
    return NextResponse.json({ detail: "Invalid or expired operator session." }, { status: 401 });
  }
  // If a session cookie already exists, rotation must stay on the same account
  // (blocks session fixation / XSS token swap onto another operator).
  const existing = readSessionCookie(req);
  if (existing) {
    const current = verifySessionToken(existing);
    if (!current || current.sub !== payload.sub) {
      return NextResponse.json(
        { detail: "Session rotation must stay on the same account." },
        { status: 403 }
      );
    }
  }
  const res = NextResponse.json({
    ok: true,
    account_id: payload.sub,
    role: payload.role,
    is_owner: payload.is_owner,
  });
  const ttl = payload.exp ? Math.max(60, payload.exp - Math.floor(Date.now() / 1000)) : SESSION_COOKIE_MAX_AGE;
  setSessionCookie(res, token, Math.min(ttl, SESSION_COOKIE_MAX_AGE));
  return res;
}

/**
 * DELETE /v1/auth/wallet/session — clear the HttpOnly session cookie (sign-out).
 */
export async function DELETE(req: Request) {
  const csrf = requireDeskClientHeader(req);
  if (csrf) return csrf;
  const res = NextResponse.json({ ok: true });
  clearSessionCookie(res);
  return res;
}

/**
 * POST /v1/auth/wallet/session/setup-bearer
 *
 * Mint a short-lived in-memory Bearer for rare cross-origin local board setup
 * (board IP). Same-origin only; CSRF header required. Never echoes the
 * HttpOnly cookie value (XSS must not exfiltrate the long-lived session).
 */
export async function POST(req: Request) {
  const csrf = requireDeskClientHeader(req);
  if (csrf) return csrf;
  const token = sessionTokenFromCookie(req);
  if (!token) {
    return NextResponse.json({ detail: "Missing operator session." }, { status: 401 });
  }
  const payload = verifySessionToken(token);
  if (!payload) {
    return NextResponse.json({ detail: "Invalid or expired operator session." }, { status: 401 });
  }
  const setupToken = issueSessionToken({
    accountId: payload.sub,
    publicKey: payload.pk,
    role: payload.role,
    isOwner: payload.is_owner,
    network: payload.network,
    ttlSeconds: SETUP_BEARER_TTL_SECONDS,
  });
  return NextResponse.json({
    token: setupToken,
    account_id: payload.sub,
    role: payload.role,
    expires_at: Math.floor(Date.now() / 1000) + SETUP_BEARER_TTL_SECONDS,
  });
}
