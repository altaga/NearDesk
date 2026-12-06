import {
  TelemetryData,
  BudgetStatus,
  AccountBudget,
  AccountBudgetSummary,
  DIDAnchorCheck,
  DerivedAddress,
  IntentQuote,
  IntentPreparation,
  ApprovalRequest,
  KeyFencingStatus,
  AuditEntry,
  AgentProfile,
  AgentEconomyMetrics,
  NearAccountStatus,
  BoardPairingStatus,
  DiscoveredNode,
  FleetRegistry,
  W3CDIDDocument,
  VerifiableCredential,
  FileListing,
  FileContent,
  BoardInfoDetail,
  BoardHealthDetail,
  ProcessItem,
  BrowserStatus,
  JobItem,
  MemoryDoc,
  VaultSecret,
  BrainItem,
} from "./types";
import {
  applyRefreshedSession,
  getMemorySessionToken,
  getStoredWalletSession,
  hydrateMemorySessionToken,
  restoreWalletSessionFromIdentity,
} from "./wallet";
import { APPROVAL_RESULT_EVENT } from "./approvalResult";
import { createBoardGate } from "./boardGate";

const API_BASE = typeof window !== "undefined" ? "/v1" : (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/v1");

/**
 * Auth for same-origin desk calls is the HttpOnly cookie. This returns the
 * in-memory token only for rare cross-origin local setup (board IP) calls.
 * It is never read from localStorage. Prefer getSessionTokenAsync after reload.
 */
export function getSessionToken(): string | null {
  if (typeof window === "undefined") return null;
  return getMemorySessionToken();
}

export async function getSessionTokenAsync(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  return (await hydrateMemorySessionToken()) || getMemorySessionToken();
}

/**
 * Same-origin fetch that relies on the HttpOnly session cookie.
 * Mutating calls send X-NearDesk-Requested-With as a CSRF companion to SameSite=Strict.
 */
export async function authedFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const method = (init.method || "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD" && !headers.has("X-NearDesk-Requested-With")) {
    headers.set("X-NearDesk-Requested-With", "desk");
  }
  return boardGate(input, method, () => fetch(input, { ...init, headers, credentials: "same-origin" }));
}

const boardGate = createBoardGate();

export type SessionCheck =
  | { status: "valid"; identity: { account_id?: string; role?: string; is_owner?: boolean; network?: string; expires_at?: number } }
  | { status: "unauthorized" }
  | { status: "offline" };

/**
 * Ask the server whether the stored session is still a valid operator session.
 *
 * Three outcomes, and they mean different things:
 * - valid       -> the session is authentic and unexpired.
 * - unauthorized-> the server explicitly rejected it (forged/expired): the
 *                  operator must sign in again.
 * - offline     -> the server could not be reached at all. The session is
 *                  NOT invalidated: an unreachable server is not a rejection.
 *
 * The check runs against the desk web app first (it verifies the token with
 * the same secret the sessions were signed with), and falls back to the board
 * API for sessions the API itself issued. That way a dead relay to the edge
 * node does not look like a broken login.
 */
export async function checkSession(): Promise<SessionCheck> {
  try {
    const res = await authedFetch("/v1/auth/wallet/session", { cache: "no-store" });
    if (res.status === 401 || res.status === 403) return { status: "unauthorized" };
    if (res.ok) return { status: "valid", identity: await res.json() };
  } catch {
    /* fall through to the board API */
  }

  try {
    const res = await authedFetch("/v1/auth/session", { cache: "no-store" });
    if (res.status === 401 || res.status === 403) return { status: "unauthorized" };
    if (!res.ok) return { status: "offline" };
    return { status: "valid", identity: await res.json() };
  } catch {
    return { status: "offline" };
  }
}

export async function fetchTelemetry(): Promise<TelemetryData | null> {
  try {
    const res = await authedFetch(`${API_BASE}/telemetry`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchBudget(): Promise<BudgetStatus | null> {
  try {
    const res = await authedFetch(`${API_BASE}/budget`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchMyBudget(): Promise<(AccountBudget & { unmetered?: boolean }) | null> {
  try {
    const res = await authedFetch(`${API_BASE}/budget/me`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchAccountBudgets(): Promise<AccountBudgetSummary | null> {
  try {
    const res = await authedFetch(`${API_BASE}/budget/accounts`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

/** Owner only: set an account's AI credit (allocated_usd) or top it up (add_usd). */
export async function setAccountBudget(
  accountId: string,
  change: { allocated_usd: number } | { add_usd: number },
): Promise<{ ok: true; budget: AccountBudget } | { ok: false; error: string }> {
  try {
    const res = await authedFetch(
      `${API_BASE}/budget/accounts/${encodeURIComponent(accountId.trim().toLowerCase())}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(change),
      },
    );
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      return { ok: false, error: body?.detail || `Could not update the budget (HTTP ${res.status}).` };
    }
    return { ok: true, budget: body };
  } catch (e: any) {
    return { ok: false, error: e?.message || "Failed to reach the NearDesk API" };
  }
}

export async function deriveAddress(chain: string, derivationPath: string = "1"): Promise<DerivedAddress | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/derive`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chain, derivation_path: derivationPath }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export interface IntentQuoteResult {
  quote: IntentQuote | null;
  error: string | null;
}

export async function fetchIntentQuote(assetIn: string, assetOut: string, amountIn: string): Promise<IntentQuoteResult> {
  try {
    const res = await authedFetch(`${API_BASE}/near/intents/quote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_in: assetIn, asset_out: assetOut, amount_in: amountIn }),
    });
    if (!res.ok) {
      let detail = `The solver network answered HTTP ${res.status}.`;
      try {
        const body = await res.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        // keep the generic message
      }
      return { quote: null, error: detail };
    }
    return { quote: (await res.json()) as IntentQuote, error: null };
  } catch (err) {
    return {
      quote: null,
      error: err instanceof Error ? err.message : "The quote request failed.",
    };
  }
}

export async function prepareIntentSwap(
  assetIn: string,
  assetOut: string,
  amountIn: string,
  recipient?: string
): Promise<IntentPreparation | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/intents/prepare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_in: assetIn, asset_out: assetOut, amount_in: amountIn, ...(recipient ? { recipient } : {}) }),
    });
    if (!res.ok) return null;
    return (await res.json()) as IntentPreparation;
  } catch {
    return null;
  }
}

export interface SwapSettlement {
  settlement?: { status?: string; amount_out?: string; destination_tx?: string[] } | null;
  note?: string;
}

/** Where the solver network says a funded swap is (its 1Click status), read through the board. */
export async function fetchSwapStatus(approvalId: string): Promise<SwapSettlement | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/intents/swaps/${approvalId}/status`, { cache: "no-store" });
    return res.ok ? ((await res.json()) as SwapSettlement) : null;
  } catch {
    return null;
  }
}

export async function fetchApprovals(): Promise<ApprovalRequest[]> {
  try {
    const res = await authedFetch(`${API_BASE}/approvals`, { cache: "no-store" });
    if (!res.ok) return [];
    return await res.json();
  } catch {
    return [];
  }
}

/**
 * Resolve an approval. Returns the resolved request (with what the board did, in
 * payload.execution_result) so it can be shown, and announces it to the rest of the desk.
 */
export async function resolveApproval(requestId: string, approved: boolean): Promise<ApprovalRequest | null> {
  try {
    const res = await authedFetch(`${API_BASE}/approvals/${requestId}/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved, resolved_by: "operator" }),
    });
    if (!res.ok) return null;
    const resolved = (await res.json()) as ApprovalRequest;
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent(APPROVAL_RESULT_EVENT, { detail: resolved }));
    }
    return resolved;
  } catch {
    return null;
  }
}

export async function fetchFencing(): Promise<KeyFencingStatus | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/fencing`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchAuditTrail(): Promise<AuditEntry[]> {
  try {
    const res = await authedFetch(`${API_BASE}/near/audit`, { cache: "no-store" });
    if (!res.ok) return [];
    return await res.json();
  } catch {
    return [];
  }
}

export async function fetchAgentProfile(): Promise<AgentProfile | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/agent/profile`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchAgentEconomy(): Promise<AgentEconomyMetrics | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/agent/economy`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchOnChainAccount(): Promise<NearAccountStatus | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/account`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchPairingStatus(): Promise<BoardPairingStatus | null> {
  try {
    const res = await authedFetch(`${API_BASE}/pair/status`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

/**
 * The operator's hardware registry, read from the chain.
 *
 * The registry lives in a NEAR contract, so this call goes to the desk web
 * app (a server function that queries a public RPC), not to the board API.
 * The board may be asleep: the ownership of the hardware does not depend on it.
 *
 * An empty list means the operator has no boards registered yet. That is not
 * an error: the desk still works, it simply has no hardware to drive. A chain
 * that cannot be read is a different thing, and it is reported as such.
 */
export async function fetchFleetRegistry(): Promise<FleetRegistry | null> {
  try {
    const res = await authedFetch("/v1/registry", {
      cache: "no-store",
      signal: AbortSignal.timeout(10000),
    });
    if (res.status === 503) {
      const body = await res.json().catch(() => null);
      return {
        operator: body?.operator || "",
        boards: [],
        count: 0,
        chain_error: true,
        detail: body?.detail || "The registry could not be read from the chain.",
      };
    }
    if (!res.ok) return null;
    const registry: FleetRegistry = await res.json();
    // A registered board is "online" when the cloud says its outbound link is up (not when this browser can
    // reach the board's own address: after setup the desk never uses that address).
    // Evaluator sessions have no chain boards under the judge account: the cloud's demo
    // device list is the fleet they may reach.
    try {
      const devs = await authedFetch("/v1/cloud/devices", { cache: "no-store", signal: AbortSignal.timeout(8000) });
      if (devs.ok) {
        const list: CloudDevice[] = (await devs.json()).devices || [];
        const deviceMatchesBoard = (d: CloudDevice, b: { board_id: string }) => {
          const bid = (b.board_id || "").trim().toLowerCase();
          if (!bid) return false;
          const candidates = [d.board_id, d.name, d.id, d.hostname]
            .filter(Boolean)
            .map((x) => String(x).trim().toLowerCase());
          return candidates.includes(bid);
        };
        if (registry.boards.length > 0) {
          registry.boards = registry.boards.map((b) => ({
            ...b,
            connected: list.some((d) => d.online && deviceMatchesBoard(d, b)),
          }));
          // Single paired cloud device online but chain label differs: still RELAY UP.
          const online = list.filter((d) => d.online);
          if (online.length === 1 && !registry.boards.some((b) => b.connected)) {
            registry.boards = registry.boards.map((b, i) =>
              i === 0 ? { ...b, connected: true } : b
            );
          }
        } else if (list.length > 0) {
          registry.boards = list.map((d) => ({
            board_id: d.board_id || d.name || d.id,
            hardware_type: d.hostname || (d.demo ? "demo board" : "paired board"),
            endpoint: "",
            connection_type: "cloud_relay",
            paired_at: d.created_at || 0,
            owner: "cloud",
            connected: !!d.online,
          }));
          registry.count = registry.boards.length;
          registry.source = "cloud_devices";
        }
      }
    } catch {
      /* without the cloud's answer the board simply is not shown as online */
    }
    return registry;
  } catch {
    return null;
  }
}

export const LOCAL_EMU_TARGETS = [
  { url: "http://127.0.0.1:8000", label: "Jetson Nano (this computer)", type: "local_node" },
  { url: "http://192.168.55.1:8000", label: "Jetson (USB cable)", type: "usb_gadget" },
];

/**
 * Boards this browser can reach right now, found by asking each known local address directly. Only the browser can
 * answer this (a board's own idea of "who is nearby" says nothing about the person's network), and only during setup:
 * once a board is paired the desk reaches it through the cloud.
 */
export async function discoverNodes(): Promise<DiscoveredNode[]> {
  const backendNodes: DiscoveredNode[] = [];
  // Client-side direct probing of the local addresses
  if (typeof window !== "undefined") {
    const localProbes = await Promise.all(
      LOCAL_EMU_TARGETS.map(async (target) => {
        const ctrl = new AbortController();
        const timeout = setTimeout(() => ctrl.abort(), 1200);
        try {
          const res = await fetch(`${target.url}/v1/health`, {
            method: "GET",
            mode: "cors",
            cache: "no-store",
            signal: ctrl.signal,
          });
          clearTimeout(timeout);
          if (res.ok) {
            const data = await res.json().catch(() => ({}));
            return {
              label: target.label,
              url: target.url,
              type: target.type,
              reachable: true,
              // The board names itself; we do not guess a name for it.
              detected_hardware: data.board_type || data.hardware || "Jetson board",
              board_id: data.board_id || undefined,
              status: "online",
            } as DiscoveredNode;
          }
        } catch {
          // Probe timed out or offline
        } finally {
          clearTimeout(timeout);
        }
        return null;
      })
    );

    // Merge: Replace unreachable backend entries with reachable local probe entries
    for (const probe of localProbes) {
      if (!probe) continue;
      const idx = backendNodes.findIndex((n) => n.url === probe.url);
      if (idx >= 0) {
        backendNodes[idx] = probe;
      } else {
        backendNodes.push(probe);
      }
    }
  }

  return backendNodes;
}

// ---------------------------------------------------------------------------
// Cloud link. Setup is the only local part: the wizard talks to the board at
// its local address ONCE, to pair it. Afterwards every call goes through the
// cloud (see app/v1/[...path]), never to the board's address.
// ---------------------------------------------------------------------------

export interface CloudLinkStatus {
  state: "unpaired" | "pairing" | "offline" | "online";
  linked: boolean;
  device_id: string | null;
  owner_account: string | null;
  board_id: string;
  code: string | null;
  code_expires_in: number;
  error: string | null;
}

export interface CloudDevice {
  id: string;
  name: string;
  board_id: string | null;
  hostname: string | null;
  online: boolean;
  last_seen: number | null;
  demo?: boolean;
  sandbox?: boolean;
  created_at?: number;
}

async function boardJson(url: string, init?: RequestInit): Promise<{ ok: boolean; status: number; body: any }> {
  const res = await fetch(url, { cache: "no-store", mode: "cors", ...init });
  const body = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, body };
}

/** Local setup call to the board's own address. */
export async function getBoardCloudLink(stationUrl: string): Promise<CloudLinkStatus | null> {
  try {
    const res = await boardJson(`${stationUrl.replace(/\/$/, "")}/v1/setup/cloud`);
    return res.ok ? (res.body as CloudLinkStatus) : null;
  } catch {
    return null;
  }
}

export async function fetchCloudDevices(): Promise<CloudDevice[]> {
  try {
    const res = await authedFetch(`${API_BASE}/cloud/devices`, { cache: "no-store" });
    if (!res.ok) return [];
    return (await res.json()).devices || [];
  } catch {
    return [];
  }
}

/**
 * Administrator-only: open or close a paired board to the read-only /judging door ("demo"), or set it aside as
 * the throwaway board behind /judges ("sandbox").
 */
export async function setCloudDeviceDemo(
  deviceId: string,
  enabled: boolean,
  kind: "demo" | "sandbox" = "demo"
): Promise<{ ok: true } | { ok: false; error: string }> {
  try {
    const res = await authedFetch(`${API_BASE}/cloud/devices/${encodeURIComponent(deviceId)}/${kind}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      return { ok: false, error: body.detail || body.error?.message || `HTTP ${res.status}` };
    }
    return { ok: true };
  } catch {
    return { ok: false, error: "Could not reach the cloud to update demo access." };
  }
}

/**
 * Pair a board to the signed-in account so it works from anywhere afterwards.
 *
 * One call does the whole ceremony: the board shows a code, the signed-in
 * operator claims it, the board receives its device token and dials out. The
 * operator only presses a button.
 */
export async function pairBoardToCloud(
  stationUrl: string,
  onProgress: (message: string) => void = () => {}
): Promise<{ ok: true; status: CloudLinkStatus } | { ok: false; error: string }> {
  const base = stationUrl.replace(/\/$/, "");
  try {
    onProgress("Checking the board...");
    const before = await getBoardCloudLink(base);
    if (!before) {
      return { ok: false, error: "Could not reach the board on this network. Setup needs to be done next to the board." };
    }
    if (before.linked) {
      // Already paired. That is only a success if it is paired to THIS account:
      // a board that belongs to someone else must not look like a finished setup.
      const me = (getStoredWalletSession()?.account_id || "").toLowerCase();
      if (before.owner_account && me && before.owner_account.toLowerCase() !== me) {
        return {
          ok: false,
          error: `This board is already paired to ${before.owner_account}. Unlink it from that account (or reset it at the board) before pairing it to yours.`,
        };
      }
      if (before.state === "online") return { ok: true, status: before };
    }

    if (!before.linked) {
      onProgress("Asking the board for a pairing code...");
      const start = await boardJson(`${base}/v1/setup/cloud/pair`, { method: "POST" });
      if (!start.ok || !start.body?.code) {
        return { ok: false, error: start.body?.detail || "The board could not start pairing." };
      }

      onProgress("Linking the board to your account...");
      const claim = await authedFetch(`${API_BASE}/cloud/pair/claim`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: start.body.code }),
      });
      const claimed = await claim.json().catch(() => ({}));
      if (!claim.ok) {
        return { ok: false, error: claimed?.detail || claimed?.error?.message || "The cloud rejected the pairing code." };
      }
      // BFF rotates the HttpOnly owner cookie and strips `token` from JSON.
      // Legacy: if a token is still present, rotate through applyRefreshedSession.
      if (claimed.token) {
        await applyRefreshedSession(String(claimed.token), "operator_owner");
      } else {
        try {
          const me = await fetch("/v1/auth/wallet/session", { credentials: "same-origin", cache: "no-store" });
          if (me.ok) {
            restoreWalletSessionFromIdentity({ ...(await me.json()), role: "operator_owner" });
          }
        } catch {
          /* cookie already set; UI hydrates on next boot */
        }
      }
    }

    onProgress("Waiting for the board to connect to the cloud...");
    const deadline = Date.now() + 45_000;
    while (Date.now() < deadline) {
      const status = await getBoardCloudLink(base);
      if (status?.state === "online") return { ok: true, status };
      if (status?.error) return { ok: false, error: status.error };
      await new Promise((r) => setTimeout(r, 1500));
    }
    return { ok: false, error: "The board paired but has not connected to the cloud yet. Check its internet connection." };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Pairing failed." };
  }
}

export async function claimBoard(boardId: string, ipAddress: string, nearAccount?: string): Promise<BoardPairingStatus | null> {
  // If claiming a local emulator directly, call the emulator's endpoint
  if (typeof window !== "undefined" && (ipAddress.includes("127.0.0.1") || ipAddress.includes("localhost"))) {
    try {
      const emuRes = await fetch(`${ipAddress}/v1/pair/claim`, {
        method: "POST",
        mode: "cors",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ board_id: boardId, ip_address: ipAddress, near_account: nearAccount }),
      });
      if (emuRes.ok) {
        const emuData = await emuRes.json();
        // Also inform the backend desk
        authedFetch(`${API_BASE}/pair/claim`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ board_id: boardId, ip_address: ipAddress, near_account: nearAccount }),
        }).catch(() => {});
        return emuData;
      }
    } catch (e) {
      console.warn("Direct emulator claim fallback to backend:", e);
    }
  }

  try {
    const res = await authedFetch(`${API_BASE}/pair/claim`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ board_id: boardId, ip_address: ipAddress, near_account: nearAccount }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

/** Ask the board to re-verify, from the chain alone, that it belongs to its owner's wallet. */
export async function fetchDIDAnchor(): Promise<DIDAnchorCheck | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/agent/did/verify`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchDIDDocument(): Promise<W3CDIDDocument | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/agent/did`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchVerifiableCredential(): Promise<VerifiableCredential | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/agent/credential`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function resolveDIDOnChain(didOrAccount: string): Promise<any> {
  try {
    const res = await authedFetch(`${API_BASE}/near/agent/did/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ did_or_account: didOrAccount }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export type ChatTier = "light" | "smart" | "heavy" | "local" | "auto";

export interface BoardCapabilities {
  local_model: { available: boolean; name: string | null };
  auto_routing: boolean;
  tiers: string[];
}

/** What this board offers beyond the basics. The desk shows only these; it never guesses from the kind of machine. */
export async function fetchBoardCapabilities(): Promise<BoardCapabilities | null> {
  try {
    const res = await authedFetch(`${API_BASE}/board/capabilities`, { cache: "no-store" });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

export async function sendChatMessage(
  messages: Array<{ role: string; content: string }>,
  tier: ChatTier = "light",
): Promise<any> {
  try {
    const res = await authedFetch(`${API_BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages, tier }),
    });
    if (!res.ok) {
      const err = await res.json();
      return { ok: false, error: err };
    }
    return await res.json();
  } catch (e: any) {
    return { ok: false, error: { message: e.message || "Failed to reach NearDesk API" } };
  }
}

// ---- chat sessions: persistent chats, turns that keep running on the board, polled progress ----
export interface ChatSessionInfo {
  id: string;
  title: string;
  created: number;
  updated: number;
  has_notes: boolean;
}
export interface StoredChatMessage {
  id: number;
  role: "user" | "assistant" | "system";
  content: string;
  meta: { tier?: string; model?: string; tool_executions?: Array<{ tool: string; arguments?: Record<string, any>; output: any }>; error?: any };
  ts: number;
}
export interface ChatSessionFull extends ChatSessionInfo {
  summary: string;
  notes: string;
  messages: StoredChatMessage[];
  running_turn: string | null;
}
export interface TurnEvents {
  state: "running" | "done" | "failed";
  events: Array<{ n: number; type: string; name?: string; tier?: string; approval?: boolean }>;
  next: number;
}

async function jsonOrNull<T>(res: Response): Promise<T | null> {
  try {
    return res.ok ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

export async function listChatSessions(): Promise<ChatSessionInfo[] | null> {
  try {
    const res = await authedFetch(`${API_BASE}/chat/sessions`, { cache: "no-store" });
    return (await jsonOrNull<{ sessions: ChatSessionInfo[] }>(res))?.sessions ?? null;
  } catch {
    return null;
  }
}
export async function createChatSession(): Promise<ChatSessionInfo | null> {
  try {
    return await jsonOrNull<ChatSessionInfo>(await authedFetch(`${API_BASE}/chat/sessions`, { method: "POST" }));
  } catch {
    return null;
  }
}
export async function getChatSession(id: string): Promise<ChatSessionFull | null> {
  try {
    return await jsonOrNull<ChatSessionFull>(await authedFetch(`${API_BASE}/chat/sessions/${id}`, { cache: "no-store" }));
  } catch {
    return null;
  }
}
export async function deleteChatSessions(ids: string[]): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/chat/sessions/delete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    });
    return res.ok;
  } catch {
    return false;
  }
}
export async function sendToChatSession(id: string, content: string, tier: ChatTier): Promise<{ turn_id?: string; error?: string }> {
  try {
    const res = await authedFetch(`${API_BASE}/chat/sessions/${id}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, tier }),
    });
    const body = await res.json().catch(() => ({}));
    if (res.ok) return { turn_id: body.turn_id };
    const code = String(body?.error?.code || body?.code || "").toLowerCase();
    if (code === "board_offline" || res.status === 503) {
      return {
        error:
          "Agent relay is down: this board has no outbound link to the cloud right now. Open Fleet, wait for RELAY UP, then retry.",
      };
    }
    return {
      error:
        typeof body.detail === "string"
          ? body.detail
          : body?.error?.message || `HTTP ${res.status}`,
    };
  } catch (e: any) {
    return { error: e?.message || "Could not reach the board through the cloud relay." };
  }
}
export async function pollChatTurn(turnId: string, after: number): Promise<TurnEvents | null> {
  try {
    return await jsonOrNull<TurnEvents>(await authedFetch(`${API_BASE}/chat/turns/${turnId}/events?after=${after}`, { cache: "no-store" }));
  } catch {
    return null;
  }
}

// -------------------------------------------------------------
// Machine: Filesystem
// -------------------------------------------------------------
export async function fetchFiles(path: string = "."): Promise<FileListing | null> {
  try {
    const res = await authedFetch(`${API_BASE}/edge/files?path=${encodeURIComponent(path)}`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchFileContent(path: string): Promise<FileContent | null> {
  try {
    const res = await authedFetch(`${API_BASE}/edge/files/read?path=${encodeURIComponent(path)}`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function saveFileContent(path: string, content: string): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/edge/files/write`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, content }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export interface BoardWallet {
  account_id: string;
  did: string;
  network: string;
  exists: boolean;
  near_balance: number;
  swap_max_usd: number;
  explorer_url: string;
  tokens?: Array<{ symbol: string; contract: string; balance: number }>;
}

/** The board's own mainnet wallet (fund it here; every swap it signs still needs the operator's approval). */
export async function fetchBoardWallet(): Promise<BoardWallet | null> {
  try {
    const res = await authedFetch(`${API_BASE}/near/wallet`, { cache: "no-store" });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

// -------------------------------------------------------------
// Board Telemetry & Processes
// -------------------------------------------------------------
export async function fetchBoardInfo(): Promise<BoardInfoDetail | null> {
  try {
    const res = await authedFetch(`${API_BASE}/board/info`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchBoardHealth(): Promise<BoardHealthDetail | null> {
  try {
    const res = await authedFetch(`${API_BASE}/board/health`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchBoardProcesses(): Promise<ProcessItem[]> {
  try {
    const res = await authedFetch(`${API_BASE}/board/processes`, { cache: "no-store" });
    if (!res.ok) return [];
    return await res.json();
  } catch {
    return [];
  }
}

// -------------------------------------------------------------
// Browser Automation
// -------------------------------------------------------------
export async function fetchBrowserStatus(): Promise<BrowserStatus | null> {
  try {
    const res = await authedFetch(`${API_BASE}/browser/status`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function performBrowserAction(action: string, url?: string, selector?: string, text?: string): Promise<any> {
  try {
    const res = await authedFetch(`${API_BASE}/browser/action`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, url, selector, text }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

/** The latest screenshot of the board's browser, as an object URL (the call carries the session; no direct board address). */
export async function fetchBrowserPreviewUrl(): Promise<string | null> {
  try {
    const res = await authedFetch(`${API_BASE}/browser/preview`, { cache: "no-store" });
    if (!res.ok) return null;
    const blob = await res.blob();
    return blob.size ? URL.createObjectURL(blob) : null;
  } catch {
    return null;
  }
}

// -------------------------------------------------------------
// Jobs Supervisor
// -------------------------------------------------------------
export async function fetchJobs(): Promise<JobItem[]> {
  try {
    const res = await authedFetch(`${API_BASE}/jobs`, { cache: "no-store" });
    if (!res.ok) return [];
    const data = await res.json();
    return data.jobs || [];
  } catch {
    return [];
  }
}

export async function cancelJob(jobId: string): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/jobs/${jobId}/cancel`, { method: "POST" });
    return res.ok;
  } catch {
    return false;
  }
}

/** What the board answered for a thing that must wait for the operator's approval. */
export interface Proposal {
  ok: boolean;
  approval_id?: string;
  error?: string;
}

async function proposal(res: Response): Promise<Proposal> {
  const body = await res.json().catch(() => ({}));
  if (res.ok && body.approval_id) return { ok: true, approval_id: body.approval_id };
  return { ok: false, error: typeof body.detail === "string" ? body.detail : body.error || `HTTP ${res.status}` };
}

const postJson = (path: string, body: unknown) =>
  authedFetch(`${API_BASE}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export async function startJob(name: string, command: string, kind: "service" | "task", port?: number): Promise<Proposal> {
  try {
    return await proposal(await postJson("/jobs/enqueue", { name, command, kind, port: port || null }));
  } catch (e: any) {
    return { ok: false, error: e?.message || "unreachable" };
  }
}
export async function fetchJobLogs(jobId: string): Promise<string> {
  try {
    const res = await authedFetch(`${API_BASE}/jobs/${jobId}/logs?tail=6000`, { cache: "no-store" });
    return res.ok ? (await res.json()).logs || "" : "";
  } catch {
    return "";
  }
}
export async function runChecks(repeat: number): Promise<Proposal> {
  try {
    return await proposal(await postJson("/jobs/checks", { repeat }));
  } catch (e: any) {
    return { ok: false, error: e?.message || "unreachable" };
  }
}
export async function fetchChecksPlan(): Promise<Array<{ label: string; command: string }>> {
  try {
    const res = await authedFetch(`${API_BASE}/jobs/checks/plan`, { cache: "no-store" });
    return res.ok ? (await res.json()).checks || [] : [];
  } catch {
    return [];
  }
}
export interface Recipe {
  name: string;
  steps?: string[];
  verify?: string;
  rollback?: string[];
}
export async function fetchRecipes(): Promise<Recipe[]> {
  try {
    const res = await authedFetch(`${API_BASE}/jobs/recipes`, { cache: "no-store" });
    return res.ok ? (await res.json()).recipes || [] : [];
  } catch {
    return [];
  }
}
export async function runRecipe(name: string): Promise<Proposal> {
  try {
    return await proposal(await postJson(`/jobs/recipes/${encodeURIComponent(name)}/run`, {}));
  } catch (e: any) {
    return { ok: false, error: e?.message || "unreachable" };
  }
}
export async function startResearch(topic: string): Promise<{ ok: boolean; session_id?: string; error?: string }> {
  try {
    const res = await postJson("/jobs/research", { topic, tier: "smart" });
    const body = await res.json().catch(() => ({}));
    return res.ok ? { ok: true, session_id: body.session_id } : { ok: false, error: typeof body.detail === "string" ? body.detail : `HTTP ${res.status}` };
  } catch (e: any) {
    return { ok: false, error: e?.message || "unreachable" };
  }
}

// ---- workspace file operations (operator only) ----
async function fileOp(path: string, body: unknown): Promise<{ ok: boolean; error?: string }> {
  try {
    const res = await postJson(path, body);
    if (res.ok) return { ok: true };
    const b = await res.json().catch(() => ({}));
    return { ok: false, error: typeof b.detail === "string" ? b.detail : `HTTP ${res.status}` };
  } catch (e: any) {
    return { ok: false, error: e?.message || "unreachable" };
  }
}
export const makeFolder = (path: string) => fileOp("/edge/files/mkdir", { path });
export const deleteFilePath = (path: string) => fileOp("/edge/files/delete", { path });
export const renameFilePath = (path: string, newName: string) => fileOp("/edge/files/rename", { path, new_name: newName });
export async function uploadFile(path: string, file: File): Promise<{ ok: boolean; error?: string }> {
  const buf = new Uint8Array(await file.arrayBuffer());
  let bin = "";
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, Array.from(buf.subarray(i, i + 0x8000)));
  return fileOp("/edge/files/upload", { path, content_base64: btoa(bin) });
}

// -------------------------------------------------------------
// Memory
// -------------------------------------------------------------
export async function fetchMemory(): Promise<MemoryDoc | null> {
  try {
    const res = await authedFetch(`${API_BASE}/memory`, { cache: "no-store" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function saveMemory(content: string): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/memory`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    });
    return res.ok;
  } catch {
    return false;
  }
}


// -------------------------------------------------------------
// Sovereign Secrets Vault (Runtime Subprocess Injection)
// -------------------------------------------------------------
export async function fetchVaultSecrets(): Promise<VaultSecret[]> {
  try {
    const res = await authedFetch(`${API_BASE}/vault`, { cache: "no-store" });
    if (!res.ok) return [];
    return await res.json();
  } catch {
    return [];
  }
}

export async function createVaultSecret(name: string, value: string): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/vault`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, value }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function deleteVaultSecret(name: string): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/vault/${encodeURIComponent(name)}`, {
      method: "DELETE",
    });
    return res.ok;
  } catch {
    return false;
  }
}

// -------------------------------------------------------------
// Operator Brains (Expert Personas & Perspectives)
// -------------------------------------------------------------
export async function fetchBrains(): Promise<BrainItem[]> {
  try {
    const res = await authedFetch(`${API_BASE}/brains`, { cache: "no-store" });
    if (!res.ok) return [];
    return await res.json();
  } catch {
    return [];
  }
}

export async function createBrain(name: string, angle: string, method: string): Promise<BrainItem | null> {
  try {
    const res = await authedFetch(`${API_BASE}/brains`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, angle, method }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function deleteBrain(name: string): Promise<boolean> {
  try {
    const res = await authedFetch(`${API_BASE}/brains/${encodeURIComponent(name)}`, {
      method: "DELETE",
    });
    return res.ok;
  } catch {
    return false;
  }
}
