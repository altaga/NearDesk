/**
 * Read the hardware registry from the chain.
 *
 * The registry is a NEAR contract: the boards an operator owns are anchored
 * there, signed by the station and consented by the wallet. This module reads
 * it through a public RPC, so the desk web app answers "which hardware do I
 * own?" without the board, without the API and without any relay in between.
 *
 * Nothing here is cached beyond the request: the chain is the source of
 * truth, and a stale registry would be worse than a slow one.
 */

import { FleetBoard, FleetRegistry } from "../types";

/** The account that hosts the registry contract. */
export const REGISTRY_CONTRACT_ID =
  process.env.NEARESK_REGISTRY_CONTRACT || "registry.neardesk-op-7708.testnet";

/** Public RPC. Any node works: the data is on chain, not on a server. */
export const REGISTRY_RPC_URL =
  process.env.NEAR_RPC_URL || "https://rpc.testnet.near.org";

export interface ChainRegistration {
  board_id: string;
  owner: string;
  station: string;
  hardware_type: string;
  endpoint: string;
  network: string;
  declaration: string;
  station_signature: string;
  station_pubkey: string;
  operator_signature: string;
  operator_pubkey: string;
  operator_nonce: string;
  operator_recipient: string;
  registered_at: number;
  active: boolean;
}

export interface RegistryRead {
  registry: FleetRegistry;
  /** Set when the chain could not be read: the list is unknown, not empty. */
  error?: string;
}

/**
 * Call a view method of the registry contract.
 *
 * The contract answers with JSON bytes. A trapped contract is reported by the
 * node inside the result (not as an RPC error), and that has to be told apart
 * from "the owner has no boards".
 */
async function callView(
  method: string,
  args: Record<string, unknown>
): Promise<{ ok: true; value: unknown } | { ok: false; error: string }> {
  const payload = {
    jsonrpc: "2.0",
    id: "neardesk-registry",
    method: "query",
    params: {
      request_type: "call_function",
      account_id: REGISTRY_CONTRACT_ID,
      method_name: method,
      args_base64: Buffer.from(JSON.stringify(args), "utf8").toString("base64"),
      finality: "final",
    },
  };

  let data: any;
  try {
    const res = await fetch(REGISTRY_RPC_URL, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
    });
    data = await res.json();
  } catch (exc) {
    return { ok: false, error: `The NEAR RPC could not be read: ${String(exc)}` };
  }

  if (data?.error) {
    return { ok: false, error: `The NEAR RPC rejected the call: ${data.error.message || data.error}` };
  }

  const result = data?.result || {};
  if (result.error) {
    return { ok: false, error: `The registry contract failed: ${result.error}` };
  }

  const raw: unknown[] = result.result || [];
  if (!raw.length) return { ok: true, value: null };

  try {
    // Depending on the node, the answer comes as base64 or as a byte array.
    const first = raw[0];
    const decoded =
      typeof first === "number"
        ? Buffer.from(raw as number[]).toString("utf8")
        : Buffer.from(first as string, "base64").toString("utf8");
    return { ok: true, value: JSON.parse(decoded) };
  } catch (exc) {
    return { ok: false, error: `The registry answered something unreadable: ${String(exc)}` };
  }
}

function toBoard(entry: ChainRegistration): FleetBoard {
  return {
    board_id: entry.board_id,
    hardware_type: entry.hardware_type || "unknown",
    endpoint: entry.endpoint || "",
    connection_type: "on-chain",
    paired_at: entry.registered_at || 0,
    owner: entry.owner,
    // The contract only stores a registration when BOTH signatures verified:
    // the station's own key and the operator's NEP-413 signature.
    on_chain_registration: "signed",
    declaration_verified: true,
    declaration_pubkey: entry.station_pubkey,
  };
}

/**
 * The boards this operator owns, according to the chain.
 *
 * The station that declared a board is part of the record, so the caller can
 * tell which edge node to talk to. The live state of the board (online,
 * telemetry) is not on chain: that is a different problem, solved by talking
 * to the station directly.
 */
export async function readRegistry(owner: string): Promise<RegistryRead> {
  const view = await callView("registrations_for", { owner });

  if (!view.ok) {
    return {
      registry: { operator: owner, boards: [], count: 0 },
      error: view.error,
    };
  }

  const entries = Array.isArray(view.value) ? (view.value as ChainRegistration[]) : [];
  const boards = entries.filter((entry) => entry && entry.active !== false).map(toBoard);

  return {
    registry: {
      operator: owner,
      boards,
      count: boards.length,
      connected_boards: [],
    },
  };
}
