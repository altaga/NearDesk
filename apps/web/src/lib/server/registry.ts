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

import nacl from "tweetnacl";
import { FleetBoard, FleetRegistry } from "../types";
import { rpcCall } from "../rpc";
import { base58Decode, nep413BorshPayload, sha256, utf8ToBytes } from "../nep413";

/** The account that hosts the registry contract. */
const DEFAULT_REGISTRY = {
  testnet: "registry-v2.neardesk-op-7708.testnet",
  mainnet: "8f34aef046575250c7bcbb607e8f53588c615e80d916b8b915c6a060221c03a8",
} as const;
export const REGISTRY_CONTRACT_ID =
  process.env.NEARDESK_REGISTRY_CONTRACT || DEFAULT_REGISTRY[process.env.NEAR_NETWORK === "mainnet" ? "mainnet" : "testnet"];

/** Public RPC. Any node works: the data is on chain, not on a server. */
export const REGISTRY_NETWORK: "testnet" | "mainnet" = process.env.NEAR_NETWORK === "mainnet" ? "mainnet" : "testnet";

export interface ChainRegistration {
  /** The board's identity: the hex of its own key. board_id below is only a label. */
  board_account: string;
  board_pubkey: string;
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

  // Any provider that answers: the public endpoints run by NEAR are being retired.
  const data = await rpcCall(REGISTRY_NETWORK, payload);
  if (!data) return { ok: false, error: "The NEAR RPC could not be read (every provider failed or is throttling)." };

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

// ---------------------------------------------------------------------------------------------
// Verification. The contract stores a registration when two signatures check out, but it does NOT
// check that the key which signed for the owner is the owner's: anyone could register a board of
// their own under somebody else's account. Reading the registry therefore re-verifies every entry
// instead of trusting the list (the board does the same in app/near_agent/did_verify.py).
// ---------------------------------------------------------------------------------------------

const DECLARATION_KIND = "neardesk.hardware.declaration.v2";

function hexToBytes(hex: string): Uint8Array {
  const clean = (hex || "").trim();
  if (clean.length % 2 !== 0 || !/^[0-9a-fA-F]*$/.test(clean)) throw new Error("bad hex");
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
}

const bytesToHex = (b: Uint8Array): string => Array.from(b).map((x) => x.toString(16).padStart(2, "0")).join("");

function rawKey(nearKey: string): Uint8Array {
  const raw = base58Decode((nearKey || "").replace(/^ed25519:/, "").trim());
  if (raw.length !== 32) throw new Error("not an Ed25519 key");
  return raw;
}

/** FullAccess keys of a NEAR account, or null when the chain cannot be read. */
async function fullAccessKeys(account: string): Promise<string[] | null> {
  try {
    const data = await rpcCall(REGISTRY_NETWORK, {
      jsonrpc: "2.0",
      id: "neardesk-registry-keys",
      method: "query",
      params: { request_type: "view_access_key_list", finality: "final", account_id: account },
    });
    if (!data) return null;
    if (data?.error) return []; // the account does not exist: it has no keys
    return (data?.result?.keys || [])
      .filter((k: any) => k?.access_key?.permission === "FullAccess")
      .map((k: any) => k.public_key);
  } catch {
    return null;
  }
}

export type EntryVerdict = { ok: true } | { ok: false; reason: string; unreadable?: boolean };

export async function verifyChainEntry(
  entry: ChainRegistration,
  owner: string,
  listKeys: (account: string) => Promise<string[] | null> = fullAccessKeys
): Promise<EntryVerdict> {
  const who = owner.toLowerCase();
  let declaration: any;
  try {
    declaration = JSON.parse(entry.declaration);
  } catch {
    return { ok: false, reason: "the declaration is not valid JSON" };
  }
  if (declaration.kind !== DECLARATION_KIND) return { ok: false, reason: "unknown declaration kind" };
  if (String(declaration.owner || "").toLowerCase() !== who || String(entry.owner || "").toLowerCase() !== who) {
    return { ok: false, reason: "it names a different owner" };
  }
  // The owner's wallet signed for THIS contract: a signature lifted from another contract is not consent.
  if (entry.operator_recipient !== REGISTRY_CONTRACT_ID || declaration.operator_recipient !== REGISTRY_CONTRACT_ID) {
    return { ok: false, reason: "the owner's signature was made for a different contract" };
  }

  try {
    // The board's identity, when the declaration carries one, must be self-consistent: key -> account -> DID.
    if (declaration.board_pubkey) {
      const hex = bytesToHex(rawKey(declaration.board_pubkey));
      if (declaration.board_account !== hex || declaration.board_did !== `did:near:${hex}`) {
        return { ok: false, reason: "the board identity is inconsistent" };
      }
      if (entry.station_pubkey !== declaration.board_pubkey) {
        return { ok: false, reason: "it was not signed by the board's own key" };
      }
    }

    const declarationBytes = utf8ToBytes(entry.declaration);
    if (!nacl.sign.detached.verify(declarationBytes, hexToBytes(entry.station_signature), rawKey(entry.station_pubkey))) {
      return { ok: false, reason: "the board's signature does not match the declaration" };
    }

    const digest = await sha256(
      nep413BorshPayload({
        message: entry.declaration,
        nonce: hexToBytes(entry.operator_nonce),
        recipient: entry.operator_recipient,
        callbackUrl: null,
      })
    );
    const operator = rawKey(entry.operator_pubkey);
    if (!nacl.sign.detached.verify(digest, hexToBytes(entry.operator_signature), operator)) {
      return { ok: false, reason: "the owner's wallet signature does not match the declaration" };
    }

    // The key that signed for the owner has to be the owner's.
    if (/^[0-9a-f]{64}$/.test(who)) {
      if (bytesToHex(operator) !== who) return { ok: false, reason: "the signing key is not the owner's (implicit account)" };
    } else {
      const keys = await listKeys(who);
      if (keys === null) return { ok: false, reason: "the owner's keys could not be read", unreadable: true };
      if (!keys.includes(entry.operator_pubkey)) return { ok: false, reason: "the signing key is not a FullAccess key of the owner" };
    }
  } catch (exc) {
    return { ok: false, reason: `malformed registration: ${String(exc)}` };
  }
  return { ok: true };
}

function toBoard(entry: ChainRegistration): FleetBoard {
  return {
    board_id: entry.board_id,
    hardware_type: entry.hardware_type || "unknown",
    endpoint: entry.endpoint || "",
    connection_type: "on-chain",
    paired_at: entry.registered_at || 0,
    owner: entry.owner,
    // Verified again on read (verifyChainEntry): the board's own signature, the owner's NEP-413
    // signature, and that the signing key is the owner's.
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
  const boards: FleetBoard[] = [];
  for (const entry of entries) {
    if (!entry || entry.active === false) continue;
    const verdict = await verifyChainEntry(entry, owner);
    if (verdict.ok) {
      boards.push(toBoard(entry));
    } else if (verdict.unreadable) {
      // The chain could not answer: the list is unknown, which is not the same as "no boards".
      return { registry: { operator: owner, boards: [], count: 0 }, error: verdict.reason };
    } else {
      // Registered under this account, but not by this account: ignore it, it is not theirs.
      console.warn(`[registry] ignoring ${entry.board_id} under ${owner}: ${verdict.reason}`);
    }
  }

  return {
    registry: {
      operator: owner,
      boards,
      count: boards.length,
      connected_boards: [],
    },
  };
}
