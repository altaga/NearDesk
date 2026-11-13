import { NextResponse } from "next/server";
import { verifySessionToken } from "../../../../../lib/server/session";

export const dynamic = "force-dynamic";

/**
 * GET /v1/auth/wallet/session
 *
 * Tells the browser whether the stored session is still a valid operator
 * session.
 *
 * It runs in the desk web app, not in the board API, so the answer does not
 * depend on the relay to the edge node: an unreachable board must not look
 * like an expired session (and an expired session must not look like an
 * unreachable board).
 */
export async function GET(req: Request) {
  const header = req.headers.get("authorization") || "";
  const token = header.startsWith("Bearer ") ? header.slice(7).trim() : "";

  if (!token) {
    return NextResponse.json(
      { detail: "Missing operator session token." },
      { status: 401 }
    );
  }

  const payload = verifySessionToken(token);
  if (!payload) {
    return NextResponse.json(
      { detail: "Invalid or expired operator session." },
      { status: 401 }
    );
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
