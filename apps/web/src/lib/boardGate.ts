/**
 * Stop hammering a board that is switched off.
 *
 * Several panels poll the board every few seconds. While it is offline the relay answers each of those with
 * 503 `board_offline`, which fills production with 5xx for a board that is merely rebooting. After such an
 * answer, background reads are answered here with the same refusal, and only one goes out now and then to see
 * whether the board is back. It never invents a success, and it never holds back a write: something the
 * operator does is always sent.
 */

const FIRST_DELAY_MS = 5000;
const MAX_DELAY_MS = 60000;

/** Routes the desk or the cloud answers by itself: they say nothing about the board. */
const NOT_THE_BOARD = /^\/v1\/(auth|budget|cloud|registry)(\/|\?|$)/;
const DEVICE_LIST = /^\/v1\/cloud\/devices(\?|$)/;

function offlineAnswer(): Response {
  const message = "The board is offline.";
  return new Response(JSON.stringify({ ok: false, error: { code: "board_offline", message }, detail: message }), {
    status: 503,
    headers: { "content-type": "application/json" },
  });
}

async function readBody(res: Response): Promise<any> {
  try {
    return await res.clone().json();
  } catch {
    return null;
  }
}

export function createBoardGate(now: () => number = Date.now) {
  let strikes = 0;
  let retryAt = 0;
  let probing = false;
  let anyOnline: boolean | null = null;

  const open = () => {
    strikes = 0;
    retryAt = 0;
  };

  return async function through(path: string, method: string, send: () => Promise<Response>): Promise<Response> {
    if (DEVICE_LIST.test(path)) {
      const res = await send();
      const devices = res.ok ? (await readBody(res))?.devices : null;
      if (Array.isArray(devices)) {
        const online = devices.some((d) => d?.online);
        // A board just dialled back in: ask it again right away instead of waiting out the delay.
        if (online && anyOnline === false) open();
        anyOnline = online;
      }
      return res;
    }

    if (!path.startsWith("/v1/") || NOT_THE_BOARD.test(path)) return send();

    const isRead = method === "GET" || method === "HEAD";
    let isProbe = false;
    if (isRead && strikes > 0) {
      if (probing || now() < retryAt) return offlineAnswer();
      probing = isProbe = true;
    }

    try {
      const res = await send();
      if (res.status === 503 && (await readBody(res))?.error?.code === "board_offline") {
        // Reads that left together fail together: that is one strike, not several.
        if (now() >= retryAt) {
          strikes += 1;
          retryAt = now() + Math.min(FIRST_DELAY_MS * 2 ** (strikes - 1), MAX_DELAY_MS);
        }
      } else if (res.status < 500) {
        open();
      }
      return res;
    } finally {
      if (isProbe) probing = false;
    }
  };
}
