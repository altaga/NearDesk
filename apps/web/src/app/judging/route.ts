import { issueSessionToken } from "../../lib/server/session";
import { SESSION_COOKIE, SESSION_COOKIE_MAX_AGE } from "../../lib/server/sessionCookie";

export const dynamic = "force-dynamic";

/**
 * GET /judging
 *
 * One click for an evaluator: no wallet, no hardware. It mints a READ-ONLY session and opens the
 * desk on the demo board its owner opened to evaluators.
 *
 * The session is not the owner's and cannot become it:
 *  - role `judge_readonly`, never an owner; it expires in two hours;
 *  - it belongs to an account id nobody can sign in as (64 hex characters with no known key);
 *  - the cloud lets it reach only boards their owner marked as demo, and only for reads and
 *    starting a chat; the board refuses everything else again by itself, and its agent can only
 *    use read tools. It cannot approve, run, write, pair, swap or allocate credit.
 *  - its AI spend comes out of whatever credit the owner allocated to JUDGE_ACCOUNT, which starts at 0.
 *
 * Off unless JUDGING_ENABLED=1 on the deployment.
 *
 * RFC 10017: the signed token is set as an HttpOnly cookie. localStorage only
 * keeps non-secret UI metadata so the desk can hydrate account_id / role.
 */

/** 64 hex characters (sha256 of "neardesk.judging.v1"): a valid implicit account id with no key behind it. */
const JUDGE_ACCOUNT = "7f4d8d5c2b9654112e6d8afd9e41bac05bab0ee739d2f0b2b4acd60901bbf7e2";
const JUDGE_TTL_SECONDS = 2 * 60 * 60;
const STORAGE_KEY = "neardesk_wallet_session";

function page(title: string, body: string, status = 200): Response {
  const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title} · NearDesk</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#08090B;color:#EDEDEF;font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;padding:24px}
main{max-width:460px;border:1px solid #1d2026;padding:28px}h1{font-size:16px;margin:0 0 10px;color:#00EC97}p{color:#8b95a5;margin:0}</style></head>
<body><main><h1>${title}</h1><p>${body}</p></main></body></html>`;
  return new Response(html, { status, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

export async function GET() {
  if (process.env.JUDGING_ENABLED !== "1") {
    return page("Evaluator access is off", "This deployment does not offer the one-click evaluator desk.", 404);
  }

  const network = process.env.NEAR_NETWORK === "mainnet" ? "mainnet" : "testnet";
  let token: string;
  try {
    token = issueSessionToken({
      accountId: JUDGE_ACCOUNT,
      publicKey: "",
      role: "judge_readonly",
      isOwner: false,
      network,
      ttlSeconds: JUDGE_TTL_SECONDS,
    });
  } catch {
    return page("Evaluator access is not configured", "The desk has no valid session secret.", 503);
  }

  const now = Date.now();
  const uiSession = {
    connected: true,
    account_id: JUDGE_ACCOUNT,
    network,
    provider: "operator_node",
    balance_near: 0,
    public_key: "",
    signature: "",
    role: "judge_readonly",
    fencing_mode: "read_only",
    verified_at: now,
    connected_at: now,
  };

  const script = `try{localStorage.setItem(${JSON.stringify(STORAGE_KEY)},${JSON.stringify(JSON.stringify(uiSession))});}catch(e){document.body.textContent="This browser blocks storage, so the desk cannot keep UI session metadata.";throw e}location.replace("/dashboard");`;
  const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Opening NearDesk</title></head><body style="background:#08090B;color:#8b95a5;font:14px ui-monospace,Menlo,Consolas,monospace;padding:24px">Opening the evaluator desk…<script>${script}</script></body></html>`;

  const cookie = `${SESSION_COOKIE}=${encodeURIComponent(token)}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${Math.min(SESSION_COOKIE_MAX_AGE, JUDGE_TTL_SECONDS)}`;
  return new Response(html, {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "set-cookie": cookie,
    },
  });
}
