import { NextResponse } from "next/server";
import {
  AUTH_RECIPIENT,
  buildChallengeMessage,
  randomNonce,
  randomSignNonce,
  CHALLENGE_TTL_SECONDS,
  challengeTag,
  deskNetwork,
} from "../../../../../lib/server/session";
import { requireDeskClientHeader } from "../../../../../lib/server/sessionCookie";

export const dynamic = "force-dynamic";

/**
 * POST /v1/auth/wallet/challenge
 *
 * Issues the message the operator's wallet has to sign, plus everything the
 * wallet needs to produce a NEP-413 signature:
 * - `sign_nonce`: the 32 random bytes that go into the signed payload
 * - `recipient`: the audience of the payload (fixed by the server)
 *
 * The auth nonce is single-use and the challenge expires in 5 minutes.
 *
 * This route is served by the desk web app itself, NOT by the board API: the
 * operator must be able to log in even when the relay to the edge node is
 * down. Verification only needs the NEAR chain, which is reachable from here.
 */
export async function POST(req: Request) {
  const csrf = requireDeskClientHeader(req);
  if (csrf) return csrf;

  let body: { account_id?: string } = {};
  try {
    body = await req.json();
  } catch {
    // An empty body is fine: the account is only known after the sign-in
    // popup is answered.
    body = {};
  }

  const accountId = (body.account_id || "").trim();
  if (accountId && (accountId.length > 64 || !/^[a-zA-Z0-9._-]+$/.test(accountId))) {
    return NextResponse.json(
      { detail: "That is not a valid NEAR account id." },
      { status: 400 }
    );
  }

  const nonce = randomNonce(16);
  const signNonce = randomSignNonce();
  const timestamp = Math.floor(Date.now() / 1000);
  const challenge = buildChallengeMessage({ nonce, timestamp });

  let tag: string;
  try {
    tag = challengeTag({ nonce, signNonce, timestamp });
  } catch {
    return NextResponse.json(
      { detail: "The desk is not configured to authenticate operators." },
      { status: 503 }
    );
  }

  return NextResponse.json({
    tag,
    network: deskNetwork(),
    challenge,
    nonce,
    sign_nonce: signNonce,
    recipient: AUTH_RECIPIENT,
    timestamp,
    ttl_seconds: CHALLENGE_TTL_SECONDS,
    expires_at: timestamp + CHALLENGE_TTL_SECONDS,
  });
}
