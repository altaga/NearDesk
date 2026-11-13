export class HttpError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly message_: string = "",
    readonly extra: Record<string, unknown> = {}
  ) {
    super(code);
  }
}

export function json(data: unknown, status = 200, headers: HeadersInit = {}): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

/**
 * Errors keep the shape the desk already reads:
 * `detail` is a human message (FastAPI style) and `error` carries the code.
 */
export function errorResponse(err: unknown): Response {
  if (err instanceof HttpError) {
    return json(
      {
        ok: false,
        error: { code: err.code, message: err.message_ || err.code, ...err.extra },
        detail: err.message_ || err.code,
      },
      err.status
    );
  }
  console.error("unhandled", err instanceof Error ? err.stack : String(err));
  return json({ ok: false, error: { code: "internal", message: "Internal error." }, detail: "Internal error." }, 500);
}

export function bearer(req: Request): string | null {
  const header = req.headers.get("authorization") || "";
  return header.toLowerCase().startsWith("bearer ") ? header.slice(7).trim() : null;
}

export function clientIp(req: Request): string {
  return req.headers.get("cf-connecting-ip") || "unknown";
}

export async function readJson(req: Request): Promise<Record<string, unknown>> {
  try {
    const body = await req.json();
    return body && typeof body === "object" && !Array.isArray(body) ? (body as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

export function str(body: Record<string, unknown>, field: string, opts: { max: number; min?: number; optional?: boolean }): string {
  const value = body[field];
  if (value == null || value === "") {
    if (opts.optional) return "";
    throw new HttpError(422, "missing_field", `Missing field: ${field}.`);
  }
  if (typeof value !== "string" || value.length > opts.max || value.length < (opts.min ?? 0)) {
    throw new HttpError(422, "invalid_field", `Invalid field: ${field}.`);
  }
  return value;
}
