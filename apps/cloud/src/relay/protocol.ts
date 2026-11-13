/** Frames on the board's WebSocket. Text JSON; bodies are base64. Mirrored by apps/api/app/cloudlink/protocol.py. */

export type ToAgent =
  | { t: "req"; id: string; method: string; path: string; headers: Record<string, string>; body?: string }
  | { t: "cancel"; id: string }
  | { t: "hello_ack" }
  | { t: "beat_ack" };

export type FromAgent =
  | { t: "hello"; version: string; hostname: string; board_id?: string }
  | { t: "beat" }
  | { t: "res"; id: string; status: number; headers: Record<string, string> }
  | { t: "chunk"; id: string; b64: string }
  | { t: "end"; id: string; error?: string };

/** Uploads travel as JSON+base64; keep well under Durable Object practical limits. */
export const MAX_REQUEST_BODY = 3 * 1024 * 1024;
/** First byte from the board (headers). An LLM turn needs headroom over a flaky link. */
export const RESPONSE_START_TIMEOUT_MS = 90_000;

/**
 * Headers the browser's request may carry to the board. `authorization` is the
 * operator's signed session: the board verifies it itself, so the cloud never
 * has to be trusted with the board's own authorization decisions.
 */
export const FORWARD_REQUEST_HEADERS = ["authorization", "content-type", "accept"];
