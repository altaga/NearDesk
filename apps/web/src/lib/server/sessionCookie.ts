/**
 * RFC 10017 BFF session cookie for the NearDesk desk.
 *
 * The signed operator session never belongs in localStorage. The BFF (Next.js
 * route handlers) holds it in an HttpOnly cookie and attaches Authorization
 * when proxying to the cloud / relay.
 *
 * Cookie name uses the __Host- prefix: Secure + Path=/ + no Domain.
 */

import { NextResponse } from "next/server";

export const SESSION_COOKIE = "__Host-nd_session";

/** Max age aligned with issued wallet sessions (24h). */
export const SESSION_COOKIE_MAX_AGE = 86_400;

export function readSessionCookie(req: Request): string | null {
  const header = req.headers.get("cookie") || "";
  for (const part of header.split(";")) {
    const [rawName, ...rest] = part.trim().split("=");
    if (rawName === SESSION_COOKIE) {
      const value = rest.join("=").trim();
      return value ? decodeURIComponent(value) : null;
    }
  }
  return null;
}

/**
 * CSRF companion for SameSite=Strict. Custom header cannot be set by a
 * cross-site form POST; desk clients always send it on mutating calls.
 * Returns a 403 response when missing, otherwise null.
 */
export function requireDeskClientHeader(req: Request): NextResponse | null {
  if (req.headers.get("x-neardesk-requested-with") !== "desk") {
    return NextResponse.json({ detail: "Missing desk client header." }, { status: 403 });
  }
  return null;
}

/**
 * Session for BFF → cloud / relay proxies: cookie only.
 * Never prefer a client-supplied Authorization header over the HttpOnly cookie
 * (XSS could otherwise swap operators while the victim cookie is still present).
 */
export function sessionTokenFromCookie(req: Request): string | null {
  return readSessionCookie(req);
}

/**
 * Prefer Authorization Bearer only for rare explicit setup paths; otherwise
 * the HttpOnly cookie. Prefer `sessionTokenFromCookie` on desk proxies.
 */
export function bearerFromRequest(req: Request): string | null {
  const header = req.headers.get("authorization") || "";
  if (header.toLowerCase().startsWith("bearer ")) {
    const token = header.slice(7).trim();
    if (token) return token;
  }
  return readSessionCookie(req);
}

export function setSessionCookie(res: NextResponse, token: string, maxAge = SESSION_COOKIE_MAX_AGE): void {
  res.cookies.set({
    name: SESSION_COOKIE,
    value: token,
    httpOnly: true,
    secure: true,
    sameSite: "strict",
    path: "/",
    maxAge,
  });
}

export function clearSessionCookie(res: NextResponse): void {
  res.cookies.set({
    name: SESSION_COOKIE,
    value: "",
    httpOnly: true,
    secure: true,
    sameSite: "strict",
    path: "/",
    maxAge: 0,
  });
}
