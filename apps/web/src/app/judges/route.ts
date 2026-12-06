import { SANDBOX_ROLE, issueSessionToken, sandboxSecret } from "../../lib/server/session";
import { SESSION_COOKIE, SESSION_COOKIE_MAX_AGE } from "../../lib/server/sessionCookie";

export const dynamic = "force-dynamic";

/**
 * GET /judges
 *
 * One click for a judge: no wallet, no hardware, nothing to type. It mints a SANDBOX session and opens the
 * desk on a throwaway board the owner set aside for this (an emulator with no funds and no secrets), where
 * the visitor can use NearDesk for real: chat, files, terminal, jobs, and approve what the agent proposes.
 *
 * What keeps that safe:
 *  - the session is role `judge_sandbox`, signed with SANDBOX_AUTH_SECRET: a different secret from the desk's, and
 *    the only one the throwaway board holds. A shell on that board can mint sandbox sessions and nothing else;
 *  - the cloud lets it reach only boards an administrator marked as sandbox, and never pair, unpair, allocate or
 *    open any other board; the board itself refuses every other role and every setup route;
 *  - the account has no key behind it, owns nothing, and its AI spend comes out of the credit an administrator
 *    allocated to it (it starts at 0), inside the desk ceiling;
 *  - it expires after four hours.
 *
 * Off unless SANDBOX_ENABLED=1 and SANDBOX_AUTH_SECRET is a real, separate secret. The signed token is set as an
 * HttpOnly cookie (RFC 10017); localStorage only keeps non-secret UI metadata.
 */

/** 64 hex characters (sha256 of "neardesk.sandbox.v1"): a valid implicit account id with no key behind it. */
const SANDBOX_ACCOUNT = "58dbfab553d57f1e849263bf489639c9cff54416e8fdc2d5c0e2ccdcd0b4626f";
const SANDBOX_TTL_SECONDS = 4 * 60 * 60;
const STORAGE_KEY = "neardesk_wallet_session";

function page(title: string, body: string, status = 200): Response {
  const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title} · NearDesk</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#08090B;color:#EDEDEF;font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;padding:24px}
main{max-width:460px;border:1px solid #1d2026;padding:28px}h1{font-size:16px;margin:0 0 10px;color:#00EC97}p{color:#8b95a5;margin:0}</style></head>
<body><main><h1>${title}</h1><p>${body}</p></main></body></html>`;
  return new Response(html, { status, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

export async function GET() {
  if (process.env.SANDBOX_ENABLED !== "1" || !sandboxSecret()) {
    return page("The judges desk is off", "This deployment does not offer the one-click sandbox desk.", 404);
  }

  const network = process.env.NEAR_NETWORK === "mainnet" ? "mainnet" : "testnet";
  let token: string;
  try {
    token = issueSessionToken({
      accountId: SANDBOX_ACCOUNT,
      publicKey: "",
      role: SANDBOX_ROLE,
      isOwner: true,
      network,
      ttlSeconds: SANDBOX_TTL_SECONDS,
    });
  } catch {
    return page("The judges desk is not configured", "The desk has no valid session secret.", 503);
  }

  const now = Date.now();
  const uiSession = {
    connected: true,
    account_id: SANDBOX_ACCOUNT,
    network,
    provider: "operator_node",
    balance_near: 0,
    public_key: "",
    signature: "",
    role: SANDBOX_ROLE,
    fencing_mode: "sandbox",
    verified_at: now,
    connected_at: now,
  };

  const script = `try{localStorage.setItem(${JSON.stringify(STORAGE_KEY)},${JSON.stringify(JSON.stringify(uiSession))});}catch(e){document.body.textContent="This browser blocks storage, so the desk cannot keep UI session metadata.";throw e}location.replace("/dashboard");`;
  const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Opening NearDesk</title></head><body style="background:#08090B;color:#8b95a5;font:14px ui-monospace,Menlo,Consolas,monospace;padding:24px">Opening the judges desk…<script>${script}</script></body></html>`;

  const cookie = `${SESSION_COOKIE}=${encodeURIComponent(token)}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${Math.min(SESSION_COOKIE_MAX_AGE, SANDBOX_TTL_SECONDS)}`;
  return new Response(html, {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "set-cookie": cookie,
    },
  });
}
