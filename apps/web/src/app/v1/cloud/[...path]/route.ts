import { proxyToCloud } from "../../../../lib/server/cloud";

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
  // Owner opens a paired board to /judging evaluators.
  if (method === "PUT" && /^devices\/[A-Za-z0-9-]{8,64}\/demo$/.test(path)) return true;
  return false;
}

async function handle(req: Request, { params }: { params: { path: string[] } }) {
  const path = (params.path || []).join("/");
  if (!allowed(req.method, path)) {
    return new Response(JSON.stringify({ detail: "Not found." }), { status: 404, headers: { "content-type": "application/json" } });
  }
  return proxyToCloud(req, `/v1/${path}`);
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const DELETE = handle;
