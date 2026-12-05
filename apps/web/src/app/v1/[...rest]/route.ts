import { NextRequest, NextResponse } from "next/server";
import { requireDeskClientHeader, sessionTokenFromCookie } from "../../../lib/server/sessionCookie";

export const dynamic = "force-dynamic";
// An LLM turn through the board can take a while: leave room for it.
export const maxDuration = 60;

/**
 * Every call to a board goes through the NearDesk cloud relay.
 *
 * There is no board address here and no local route: the board dials OUT to the
 * cloud once it is paired, and this proxy asks the cloud to carry the request to
 * the signed-in operator's board. Local addresses exist only during setup.
 */
const cloudBase = (): string => (process.env.DESK_CLOUD_URL || "").trim().replace(/\/$/, "");

// Headers worth forwarding (auth comes from the HttpOnly session cookie only).
const FORWARD = ["content-type", "accept", "x-desk-device"];

async function handle(req: NextRequest, { params }: { params: Promise<{ rest: string[] }> }) {
  // The catch-all is NOT called "path": on Vercel a query key named like a dynamic segment (?path=) is replaced by
  // the segment, so every file call would silently lose its path. Keep the segment name away from query keys.
  const subPath = ((await params).rest || []).join("/");

  // Retired endpoint: an older board may still serve it, and it signs sign-in
  // challenges with the board's own key. Never forward it.
  if (subPath.replace(/\/+$/, "") === "auth/sign_challenge") {
    return NextResponse.json({ detail: "Not found." }, { status: 404 });
  }

  const method = req.method.toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    const csrf = requireDeskClientHeader(req);
    if (csrf) return csrf;
  }

  const base = cloudBase();
  if (!base) {
    return NextResponse.json(
      { ok: false, error: { code: "CLOUD_NOT_CONFIGURED", message: "The NearDesk cloud is not configured." }, detail: "The NearDesk cloud is not configured." },
      { status: 503 }
    );
  }

  const headers = new Headers();
  for (const name of FORWARD) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }
  const token = sessionTokenFromCookie(req);
  if (token) headers.set("authorization", `Bearer ${token}`);

  const hasBody = method !== "GET" && method !== "HEAD";
  try {
    const res = await fetch(`${base}/v1/relay/${subPath}${req.nextUrl.search}`, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      cache: "no-store",
    });

    const resHeaders = new Headers();
    res.headers.forEach((v, k) => {
      const lk = k.toLowerCase();
      if (lk !== "content-encoding" && lk !== "transfer-encoding" && lk !== "content-length") resHeaders.set(k, v);
    });
    // Stream the answer through: a chat reply should not wait for the last byte.
    return new NextResponse(res.body, { status: res.status, headers: resHeaders });
  } catch {
    return NextResponse.json(
      {
        ok: false,
        error: { code: "CLOUD_UNREACHABLE", message: "The NearDesk cloud did not answer." },
        detail: "The NearDesk cloud did not answer.",
      },
      { status: 502 }
    );
  }
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const DELETE = handle;
export const PATCH = handle;
