import { NextResponse } from "next/server";
import { proxyToCloud } from "../../../../lib/server/cloud";
import { setSessionCookie, requireDeskClientHeader } from "../../../../lib/server/sessionCookie";
import { verifySessionToken } from "../../../../lib/server/session";

export const dynamic = "force-dynamic";

/**
 * The few cloud endpoints the browser calls directly (not through a board):
 * claim a pairing code, list the account's boards, unpair one. An allowlist,
 * not a blind proxy: the cloud's gateway and ledger have their own routes.
 */
function allowed(method: string, path: string): boolean {
  if (method === "POST" && path === "pair/claim") return true;
  if (method === "GET" && path === "devices") return true;
  if (method === "DELETE" && /^devices\/[A-Za-z0-9-]{8,64}$/.test(path)) return true;
  // An administrator opens a paired board to /judging evaluators, or sets it aside as the /judges sandbox.
  if (method === "PUT" && /^devices\/[A-Za-z0-9-]{8,64}\/(demo|sandbox)$/.test(path)) return true;
  return false;
}

/**
 * Pair claim returns a refreshed owner session from the Worker. Rotate the
 * HttpOnly cookie here and strip `token` from the JSON so XSS never sees it.
 */
async function claimAndSetCookie(req: Request): Promise<NextResponse> {
  const csrf = requireDeskClientHeader(req);
  if (csrf) return csrf;

  const upstream = await proxyToCloud(req, "/v1/pair/claim");
  const raw = await upstream.arrayBuffer();
  let body: Record<string, unknown> = {};
  try {
    body = JSON.parse(new TextDecoder().decode(raw)) as Record<string, unknown>;
  } catch {
    return new NextResponse(raw, {
      status: upstream.status,
      headers: { "content-type": upstream.headers.get("content-type") || "application/json" },
    });
  }

  const token = typeof body.token === "string" ? body.token.trim() : "";
  const { token: _drop, ...safe } = body;
  const res = NextResponse.json(safe, { status: upstream.status });
  if (upstream.ok && token) {
    const payload = verifySessionToken(token);
    if (payload) {
      const ttl = payload.exp
        ? Math.max(60, payload.exp - Math.floor(Date.now() / 1000))
        : 86_400;
      setSessionCookie(res, token, Math.min(ttl, 86_400));
    }
  }
  return res;
}

async function handle(req: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const path = ((await params).path || []).join("/");
  if (!allowed(req.method, path)) {
    return new Response(JSON.stringify({ detail: "Not found." }), {
      status: 404,
      headers: { "content-type": "application/json" },
    });
  }
  if (req.method === "POST" && path === "pair/claim") {
    return claimAndSetCookie(req);
  }
  return proxyToCloud(req, `/v1/${path}`);
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const DELETE = handle;
