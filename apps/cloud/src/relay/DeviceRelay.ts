import { DurableObject } from "cloudflare:workers";
import { markHello, markPresence } from "../devices/service";
import { Env, nowSec } from "../env";
import { json } from "../http";
import { FromAgent, MAX_REQUEST_BODY, RESPONSE_START_TIMEOUT_MS, ToAgent } from "./protocol";

type Head = { status: number; headers: Record<string, string> };

type Pending = {
  writer: WritableStreamDefaultWriter<Uint8Array>;
  start: (head: Head) => void;
  fail: (reason: string) => void;
  started: boolean;
};

const AGENT = "agent";

/** One per board. Holds the board's outbound socket and bridges HTTP onto it. */
export class DeviceRelay extends DurableObject<Env> {
  private pending = new Map<string, Pending>();

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  async fetch(req: Request): Promise<Response> {
    const { pathname } = new URL(req.url);
    if (pathname === "/agent") return this.acceptAgent(req);
    if (pathname === "/proxy") return this.proxy(req);
    if (pathname === "/status") return json({ online: Boolean(this.agent()) });
    if (pathname === "/kick") {
      for (const ws of this.ctx.getWebSockets(AGENT)) ws.close(4001, "unlinked");
      return json({ ok: true });
    }
    return json({ detail: "not_found" }, 404);
  }

  private agent(): WebSocket | null {
    return this.ctx.getWebSockets(AGENT).find((ws) => ws.readyState === WebSocket.OPEN) ?? null;
  }

  /** A failed send means the socket is half-open. Close it so the board dials back. */
  private send(ws: WebSocket, frame: ToAgent): boolean {
    try {
      ws.send(JSON.stringify(frame));
      return true;
    } catch {
      try {
        ws.close(1011, "send failed");
      } catch {
        /* The runtime already dropped this socket. */
      }
      return false;
    }
  }

  private failAll(reason: string): void {
    for (const [id, pending] of this.pending) {
      this.pending.delete(id);
      if (!pending.started) pending.fail(reason);
      pending.writer.abort(reason).catch(() => undefined);
    }
  }

  private async acceptAgent(req: Request): Promise<Response> {
    const deviceId = req.headers.get("x-device-id") || "";
    this.failAll("board_reconnecting");
    for (const old of this.ctx.getWebSockets(AGENT)) old.close(4000, "replaced");
    const { 0: client, 1: server } = new WebSocketPair();
    this.ctx.acceptWebSocket(server, [AGENT]);
    await this.ctx.storage.put("device_id", deviceId);
    return new Response(null, { status: 101, webSocket: client });
  }

  private async proxy(req: Request): Promise<Response> {
    const path = req.headers.get("x-path") || "/";
    const agent = this.agent();
    if (!agent) return json({ ok: false, error: { code: "board_offline", message: "The board is offline." }, detail: "The board is offline." }, 503);

    const raw = req.method === "GET" || req.method === "HEAD" ? null : await req.arrayBuffer();
    if (raw && raw.byteLength > MAX_REQUEST_BODY) {
      return json({ ok: false, error: { code: "body_too_large", message: "Request too large." }, detail: "Request too large." }, 413);
    }

    const id = crypto.randomUUID();
    const { readable, writable } = new TransformStream<Uint8Array, Uint8Array>();
    const head = new Promise<Head>((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("board_timeout")), RESPONSE_START_TIMEOUT_MS);
      this.pending.set(id, {
        writer: writable.getWriter(),
        started: false,
        start: (h) => {
          clearTimeout(timer);
          resolve(h);
        },
        fail: (reason) => {
          clearTimeout(timer);
          reject(new Error(reason));
        },
      });
    });

    const sent = this.send(agent, {
      t: "req",
      id,
      method: req.method,
      path,
      headers: JSON.parse(req.headers.get("x-forward-headers") || "{}"),
      body: raw && raw.byteLength ? Buffer.from(raw).toString("base64") : undefined,
    });
    if (!sent) this.pending.get(id)?.fail("board_offline");

    try {
      const { status, headers } = await head;
      return new Response(readable, { status, headers });
    } catch (err) {
      this.pending.delete(id);
      const reason = err instanceof Error ? err.message : "board_error";
      const message = reason === "board_timeout" ? "The board did not answer in time." : "The board link dropped. Try again.";
      return json({ ok: false, error: { code: reason, message }, detail: message }, reason === "board_timeout" ? 504 : 502);
    }
  }

  async webSocketMessage(ws: WebSocket, message: string | ArrayBuffer): Promise<void> {
    const text = typeof message === "string" ? message : new TextDecoder().decode(message);
    if (!this.ctx.getTags(ws).includes(AGENT)) return;
    let frame: FromAgent;
    try {
      frame = JSON.parse(text) as FromAgent;
    } catch {
      return;
    }
    await this.onAgentFrame(ws, frame);
  }

  private async onAgentFrame(ws: WebSocket, frame: FromAgent): Promise<void> {
    switch (frame.t) {
      case "res": {
        const p = this.pending.get(frame.id);
        if (p && !p.started) {
          p.started = true;
          p.start({ status: frame.status, headers: frame.headers });
        }
        return;
      }
      case "chunk": {
        const p = this.pending.get(frame.id);
        p?.writer.write(Buffer.from(frame.b64, "base64")).catch(() => this.cancel(frame.id));
        return;
      }
      case "end": {
        const p = this.pending.get(frame.id);
        if (!p) return;
        this.pending.delete(frame.id);
        if (!p.started) p.fail(frame.error || "board_error");
        (frame.error ? p.writer.abort(frame.error) : p.writer.close()).catch(() => undefined);
        return;
      }
      case "hello": {
        const deviceId = await this.ctx.storage.get<string>("device_id");
        if (deviceId) {
          try {
            await markPresence(this.env, deviceId, true, nowSec());
            await markHello(this.env, deviceId, {
              hostname: typeof frame.hostname === "string" ? frame.hostname.slice(0, 80) : null,
              boardId: typeof frame.board_id === "string" ? frame.board_id.slice(0, 40) : null,
            });
          } catch {
            // Presence and metadata must not tear down the board socket.
          }
        }
        this.send(ws, { t: "hello_ack" });
        return;
      }
      case "beat":
        this.send(ws, { t: "beat_ack" });
        return;
    }
  }

  private cancel(id: string): void {
    if (!this.pending.delete(id)) return;
    const agent = this.agent();
    if (agent) this.send(agent, { t: "cancel", id });
  }

  async webSocketClose(ws: WebSocket): Promise<void> {
    if (!this.ctx.getTags(ws).includes(AGENT)) return;
    const stillUp = this.ctx.getWebSockets(AGENT).some((other) => other !== ws && other.readyState === WebSocket.OPEN);
    if (stillUp) return;
    for (const [id, p] of this.pending) {
      this.pending.delete(id);
      if (!p.started) p.fail("board_offline");
      p.writer.abort("board_offline").catch(() => undefined);
    }
    const deviceId = await this.ctx.storage.get<string>("device_id");
    if (deviceId) await markPresence(this.env, deviceId, false, nowSec()).catch(() => undefined);
  }

  async webSocketError(ws: WebSocket): Promise<void> {
    await this.webSocketClose(ws);
  }
}
