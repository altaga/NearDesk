import { NextResponse } from "next/server";
import { verifySessionToken } from "../../../lib/server/session";
import { readRegistry } from "../../../lib/server/registry";
import { sessionTokenFromCookie } from "../../../lib/server/sessionCookie";

export const dynamic = "force-dynamic";

/**
 * GET /v1/registry
 *
 * The operator's hardware registry, read from the chain.
 *
 * The registry is a NEAR contract, so this server function talks to a public
 * RPC and nothing else: no board API, no relay, no tunnel. The board may be
 * asleep and the answer is still the same.
 *
 * The session is required: the registry of an operator is only readable by
 * that operator. No session, no registry (fail closed). Auth comes from the
 * HttpOnly cookie via the BFF (never a client-supplied Authorization header).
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
    return NextResponse.json(
      { detail: "Invalid or expired operator session." },
      { status: 401 }
    );
  }

  const { registry, error } = await readRegistry(payload.sub);

  if (error) {
    // The chain could not be read. That is not an empty registry, and the
    // client has to be able to tell the difference.
    return NextResponse.json(
      { detail: error, operator: payload.sub, boards: [], count: 0, chain_error: true },
      { status: 503 }
    );
  }

  return NextResponse.json({ ...registry, source: "near-contract", contract: undefined });
}
