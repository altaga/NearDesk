import { authRoutes } from "./auth/routes";
import { budgetRoutes } from "./budget/routes";
import { Env } from "./env";
import { attestationRoutes } from "./attestation/routes";
import { gatewayRoutes } from "./gateway/routes";
import { errorResponse, json } from "./http";
import { pairingRoutes } from "./pairing/routes";
import { DeviceRelay } from "./relay/DeviceRelay";
import { relayRoutes } from "./relay/routes";
import { Router } from "./router";

export { DeviceRelay };

const router = new Router<Env>();
authRoutes(router);
budgetRoutes(router);
gatewayRoutes(router);
attestationRoutes(router);
pairingRoutes(router);
relayRoutes(router);

/** Browser calls come from the desk web app (or local dev). Boards do not use CORS. */
const ALLOWED_ORIGINS = new Set(["https://neardesk.vercel.app"]);

function allowOrigin(origin: string | null): string | null {
  if (!origin) return null;
  if (ALLOWED_ORIGINS.has(origin)) return origin;
  try {
    const host = new URL(origin).hostname;
    if (host === "localhost" || host === "127.0.0.1") return origin;
    // Preview deployments: neardesk-*.vercel.app only (never any host that merely contains "neardesk").
    if (/^neardesk-[a-z0-9-]+\.vercel\.app$/i.test(host)) return origin;
  } catch {
    /* not a URL */
  }
  return null;
}

function withCors(req: Request, res: Response): Response {
  // A WebSocket upgrade (the board dialing in) must pass through untouched.
  if (res.status === 101 || (res as Response & { webSocket?: unknown }).webSocket) return res;
  const headers = new Headers(res.headers);
  headers.set("vary", "Origin");
  headers.set("access-control-allow-methods", "GET, POST, PUT, DELETE, OPTIONS");
  headers.set("access-control-allow-headers", "authorization, content-type, x-desk-device");
  const origin = allowOrigin(req.headers.get("origin"));
  if (origin) headers.set("access-control-allow-origin", origin);
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
}

export default {
  async fetch(req: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    if (req.method === "OPTIONS") return withCors(req, new Response(null, { status: 204 }));
    try {
      const { pathname } = new URL(req.url);
      if (req.method === "GET" && pathname === "/health") return withCors(req, json({ ok: true, app: "NearDesk", service: "cloud" }));
      return withCors(req, await router.handle(req, env, ctx));
    } catch (err) {
      return withCors(req, errorResponse(err));
    }
  },
};
