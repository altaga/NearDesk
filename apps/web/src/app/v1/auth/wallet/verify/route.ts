import { NextResponse } from "next/server";
import { rpcCall } from "../../../../../lib/rpc";
import {
  AUTH_RECIPIENT,
  buildChallengeMessage,
  consumeNonce,
  issueSessionToken,
  CHALLENGE_TTL_SECONDS,
  challengeTagValid,
  deskNetwork,
} from "../../../../../lib/server/session";
import {
  base64ToBytes,
  verifyNearSignature,
} from "../../../../../lib/nep413";
import { requireDeskClientHeader, setSessionCookie } from "../../../../../lib/server/sessionCookie";

export const dynamic = "force-dynamic";


/**
 * Is this public key actually an access key of the account on chain?
 *
 * The signature proves who signed; the chain proves that the key belongs to
 * the account that claims it. Both are required.
 *
 * The result distinguishes "the key is not authorized" from "the chain did not
 * answer": the public testnet RPC throttles by IP (HTTP 429) and a hiccup
 * there must never be reported as a missing key, or the operator is locked
 * out of their own desk for no reason.
 */
async function keyIsAuthorizedOnChain(
  accountId: string,
  publicKey: string,
  network: string
): Promise<{ authorized: boolean; chainAnswered: boolean }> {
  const cleanKey = publicKey.startsWith("ed25519:") ? publicKey : `ed25519:${publicKey}`;

  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      // Every known RPC provider is tried: one being throttled or retired must not lock anyone out.
      const data = await rpcCall(network === "mainnet" ? "mainnet" : "testnet", {
        jsonrpc: "2.0",
        id: "neardesk-key-verify",
        method: "query",
        params: { request_type: "view_access_key_list", finality: "final", account_id: accountId },
      });
      if (!data) {
        await new Promise((r) => setTimeout(r, 800 * (attempt + 1)));
        continue;
      }
      if (data?.error) {
        // The account does not exist / has no keys: the chain answered.
        return { authorized: false, chainAnswered: true };
      }
      // Only FullAccess keys may sign in: a FunctionCall key is a limited
      // key (typically handed to a dApp) and must never become an operator.
      const keys: string[] = (data?.result?.keys || [])
        .filter(
          (k: { access_key?: { permission?: unknown } }) =>
            k?.access_key?.permission === "FullAccess"
        )
        .map((k: { public_key?: string }) => k?.public_key)
        .filter(Boolean);
      return { authorized: keys.includes(cleanKey), chainAnswered: true };
    } catch {
      await new Promise((r) => setTimeout(r, 800 * (attempt + 1)));
    }
  }
  return { authorized: false, chainAnswered: false };
}

/**
 * Does this account own a paired board? The cloud is the record: a board is
 * paired to an account once, during local setup, and that account is its owner.
 * If the cloud cannot be reached the session is a fenced guest (the safe default).
 */
async function resolveOwnership(accountId: string): Promise<boolean> {
  const base = (process.env.DESK_CLOUD_URL || "").trim().replace(/\/$/, "");
  if (!base) return false;
  try {
    const service = (process.env.DESK_AUTH_SECRET || "").trim();
    if (!service || service.length < 16) return false;
    const res = await fetch(`${base}/v1/ownership/${encodeURIComponent(accountId.toLowerCase())}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
      headers: { "x-desk-service": service },
    });
    if (!res.ok) return false;
    return (await res.json())?.is_owner === true;
  } catch {
    return false;
  }
}

/**
 * Candidate values for the optional `callbackUrl` of the NEP-413 payload.
 *
 * Meteor signs it as `None` (always tried); wallets that follow the spec
 * literally may include the page URL, so the origin of the request is tried
 * too.
 */
function requestCallbackUrls(req: Request): string[] {
  const host = req.headers.get("host") || "";
  const proto = req.headers.get("x-forwarded-proto") || "https";
  const urls: string[] = [];
  if (host) {
    urls.push(`${proto}://${host}`);
    urls.push(`${proto}://${host}/login`);
  }
  return urls;
}

/**
 * POST /v1/auth/wallet/verify
 *
 * The server function that decides whether the operator is who they claim to
 * be:
 *
 *  1. the challenge must be well formed and still fresh,
 *  2. the nonce must not have been used before,
 *  3. the signature must verify against the public key (NEP-413),
 *  4. that public key must be an on-chain access key of the account,
 *  5. only then a signed session is issued.
 *
 * Anything else is a 401 and no session exists.
 */
export async function POST(req: Request) {
  const csrf = requireDeskClientHeader(req);
  if (csrf) return csrf;

  let body: {
    account_id?: string;
    public_key?: string;
    signature?: string;
    nonce?: string;
    sign_nonce?: string;
    timestamp?: number;
    network?: string;
    client_mode?: string;
    tag?: string;
  };

  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON body." }, { status: 400 });
  }

  const accountId = (body.account_id || "").trim();
  const publicKey = (body.public_key || "").trim();
  const signature = (body.signature || "").trim();
  const nonce = (body.nonce || "").trim();
  const signNonce = body.sign_nonce || "";
  const timestamp = Number(body.timestamp);
  const tag = (body.tag || "").trim();
  const network = deskNetwork();
  if (body.network && body.network !== network) {
    return NextResponse.json(
      {
        detail: `This desk runs on NEAR ${network}. Switch the network selector to ${network} and sign in again.`,
        code: "NETWORK_MISMATCH",
      },
      { status: 400 }
    );
  }

  if (!accountId || !publicKey || !signature || !nonce) {
    return NextResponse.json(
      { detail: "account_id, public_key, signature and nonce are required." },
      { status: 400 }
    );
  }

  // 1. Freshness
  const now = Math.floor(Date.now() / 1000);
  if (
    !Number.isFinite(timestamp) ||
    now - timestamp > CHALLENGE_TTL_SECONDS ||
    timestamp - now > 60
  ) {
    return NextResponse.json(
      { detail: "Challenge expired. Request a fresh one and try again." },
      { status: 401 }
    );
  }

  // 1b. The challenge must be one this server issued (HMAC-tagged)
  let issued = false;
  try {
    issued = challengeTagValid({ nonce, signNonce, timestamp }, tag);
  } catch {
    return NextResponse.json(
      { detail: "The desk is not configured to authenticate operators." },
      { status: 503 }
    );
  }
  if (!issued) {
    return NextResponse.json(
      { detail: "Unrecognized challenge. Request a fresh one and try again.", code: "UNKNOWN_CHALLENGE" },
      { status: 401 }
    );
  }

  // 2. Single use — shared D1 via the cloud Worker so Vercel instances agree.
  // Fall back to the in-process map only when the cloud is unreachable (fail soft
  // on availability, not on security of the HMAC-tagged challenge itself).
  let nonceTaken = false;
  const cloudBase = (process.env.DESK_CLOUD_URL || "").trim().replace(/\/$/, "");
  const service = (process.env.DESK_AUTH_SECRET || "").trim();
  if (cloudBase && service.length >= 16) {
    try {
      const res = await fetch(`${cloudBase}/v1/auth/nonce/consume`, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-desk-service": service,
        },
        body: JSON.stringify({ nonce }),
        cache: "no-store",
        signal: AbortSignal.timeout(5000),
      });
      if (res.status === 409) {
        return NextResponse.json(
          { detail: "Challenge already used. Request a fresh one and try again." },
          { status: 401 }
        );
      }
      if (res.ok) nonceTaken = true;
    } catch {
      /* fall through to local map */
    }
  }
  if (!nonceTaken && !consumeNonce(nonce)) {
    return NextResponse.json(
      { detail: "Challenge already used. Request a fresh one and try again." },
      { status: 401 }
    );
  }

  // 3. The signature itself.
  //    The message is rebuilt from the data the server issued, and the
  //    recipient is the server's constant: the client cannot choose what
  //    gets signed.
  const message = buildChallengeMessage({ nonce, timestamp });
  let signNonceBytes: Uint8Array | undefined;
  try {
    signNonceBytes = signNonce ? base64ToBytes(signNonce) : undefined;
  } catch {
    signNonceBytes = undefined;
  }

  const signatureCheck = await verifyNearSignature({
    message,
    nonceBytes: signNonceBytes,
    nonceText: signNonce || undefined,
    recipient: AUTH_RECIPIENT,
    callbackUrls: requestCallbackUrls(req),
    publicKey,
    signature,
  });

  if (!signatureCheck.valid) {
    // The browser said it verified this signature. If so, the mismatch is
    // ours (the challenge was rebuilt differently), not the wallet's: say so
    // instead of sending the operator back to their wallet.
    if (body.client_mode) {
      return NextResponse.json(
        {
          detail:
            "The browser verified this signature but the server could not reproduce the check. The challenge was probably rebuilt differently. Please retry.",
          code: "SIGNATURE_MODE_MISMATCH",
          client_mode: body.client_mode,
        },
        { status: 401 }
      );
    }
    return NextResponse.json(
      {
        detail:
          "The wallet signature does not match the challenge. It was probably signed with a different key or message.",
        code: "INVALID_SIGNATURE",
      },
      { status: 401 }
    );
  }

  // 4. The key must belong to the account on chain
  const { authorized, chainAnswered } = await keyIsAuthorizedOnChain(
    accountId,
    publicKey,
    network
  );

  if (!chainAnswered) {
    return NextResponse.json(
      {
        detail:
          "The NEAR chain RPC is not answering right now (rate limited or unreachable). Your wallet is fine - try again in a moment.",
        code: "RPC_UNAVAILABLE",
      },
      { status: 503 }
    );
  }

  if (!authorized) {
    return NextResponse.json(
      {
        detail: `The signing key is not an authorized on-chain access key of ${accountId}.`,
        code: "KEY_NOT_AUTHORIZED",
      },
      { status: 401 }
    );
  }

  // 5. Session
  const isOwner = await resolveOwnership(accountId);
  const role = isOwner ? "operator_owner" : "guest_fenced";

  const token = issueSessionToken({
    accountId,
    publicKey,
    role,
    isOwner,
    network,
  });

  // HttpOnly cookie is the durable session (RFC 10017). No session token in
  // the JSON body — XSS must not receive a Bearer to stash. Rare cross-origin
  // board setup uses POST /v1/auth/wallet/session/setup-bearer instead.
  const res = NextResponse.json({
    verified: true,
    account_id: accountId,
    public_key: publicKey,
    role,
    is_owner: isOwner,
    network,
    expires_in: 86400,
    signature_verified_at: now,
    signature_mode: signatureCheck.mode,
    fencing_mode: isOwner ? "Fenced Root Execution" : "Sandboxed Guest",
  });
  setSessionCookie(res, token);
  return res;
}
