/**
 * Proxy to the NearDesk cloud (the Cloudflare Worker in apps/cloud).
 *
 * AI credits and the budget ledger live there and nowhere else: not on boards,
 * not in this app. This helper only forwards the operator's signed session; the
 * Worker verifies it and decides.
 */
import { NextResponse } from "next/server";
import { requireDeskClientHeader, sessionTokenFromCookie } from "./sessionCookie";

const cloudBase = (): string => (process.env.DESK_CLOUD_URL || "").trim().replace(/\/$/, "");

export async function proxyToCloud(req: Request, path: string): Promise<NextResponse> {
  const method = req.method.toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    const csrf = requireDeskClientHeader(req);
    if (csrf) return csrf;
  }

  const base = cloudBase();
  if (!base) {
    return NextResponse.json(
      { detail: "The NearDesk cloud is not configured (DESK_CLOUD_URL).", error: { code: "CLOUD_NOT_CONFIGURED" } },
      { status: 503 }
    );
  }

  const headers = new Headers();
  const token = sessionTokenFromCookie(req);
  if (token) headers.set("authorization", `Bearer ${token}`);
  const type = req.headers.get("content-type");
  if (type) headers.set("content-type", type);

  const hasBody = method !== "GET" && method !== "HEAD";
  try {
    const res = await fetch(`${base}${path}`, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(60_000),
    });
    return new NextResponse(await res.arrayBuffer(), {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") || "application/json" },
    });
  } catch {
    return NextResponse.json(
      { detail: "The NearDesk cloud did not answer.", error: { code: "CLOUD_UNREACHABLE" } },
      { status: 502 }
    );
  }
}
