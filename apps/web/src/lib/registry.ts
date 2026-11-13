/**
 * The hardware registry, from the browser's side.
 *
 * The registry lives in a NEAR contract. Registering a board is a two party
 * ceremony:
 *
 *  1. the **station** proposes the declaration and signs it with its own key;
 *  2. the **operator** signs the very same bytes with the wallet (NEP-413);
 *  3. the **station** publishes it: the contract checks both signatures.
 *
 * The browser only takes part in step 2: it signs and hands the signature
 * over. It never decides who owns what.
 */

import { DEFAULT_NETWORK } from "./rpc";
import { decodeSignature, verifyNearSignature } from "./nep413";

export interface RegistryProposal {
  contract: string;
  declaration: Record<string, unknown>;
  /** The exact bytes both sides sign. */
  declaration_message: string;
  /** 32 bytes, hex encoded. */
  operator_nonce: string;
  operator_recipient: string;
  station_signature: string;
  station_pubkey: string;
}

export interface OperatorSignature {
  signature: string;
  publicKey: string;
}

/** Hex -> bytes. */
export function hexToBytes(value: string): Uint8Array {
  const clean = value.trim().replace(/^0x/, "");
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(clean.substr(i * 2, 2), 16);
  }
  return out;
}

/** Bytes -> hex. */
export function bytesToHex(bytes: Uint8Array): string {
  let out = "";
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, "0");
  }
  return out;
}

function nonceArray(hex: string): number[] {
  return Array.from(hexToBytes(hex));
}

/**
 * Ask the wallet to sign the declaration.
 *
 * The message, the nonce and the recipient have to be exactly what the
 * station sent: the contract rebuilds the NEP-413 payload from them and
 * verifies the signature against it.
 */
export async function signDeclarationWithWallet(params: {
  message: string;
  nonceHex: string;
  recipient: string;
  accountId: string;
}): Promise<OperatorSignature> {
  if (typeof window === "undefined") {
    throw new Error("Window environment not available");
  }

  const win = window as any;
  const injected = win.meteorWallet || win.near || win.meteor || null;

  let sdkWallet: any | null = null;
  try {
    const { MeteorWallet } = await import("@meteorwallet/sdk");
    const { BrowserLocalStorageKeyStore } = await import("@near-js/keystores-browser");
    const keyStore = new BrowserLocalStorageKeyStore(window.localStorage, "_meteor_wallet");
    sdkWallet = new MeteorWallet({ networkId: DEFAULT_NETWORK, keyStore: keyStore as any });
  } catch (err) {
    console.warn("MeteorWallet SDK not available, using the injected extension:", err);
  }

  const messageParams = {
    message: params.message,
    nonce: nonceArray(params.nonceHex),
    recipient: params.recipient,
  };

  const attempt = async (sign: () => Promise<any>): Promise<OperatorSignature | null> => {
    const res = await sign();
    const payload = res?.payload ?? res;
    const signature = payload?.signature;
    const publicKey = payload?.publicKey || payload?.public_key || "";
    if (!signature || !publicKey) return null;

    // Check locally that the signature really covers this declaration: the
    // station would reject it anyway, but the operator deserves a clear error.
    const check = await verifyNearSignature({
      message: params.message,
      nonceBytes: hexToBytes(params.nonceHex),
      nonceText: params.nonceHex,
      recipient: params.recipient,
      callbackUrls: [null],
      publicKey,
      signature,
    });
    if (!check.valid) return null;

    const raw = decodeSignature(signature);
    if (!raw) return null;

    return { signature: bytesToHex(raw), publicKey };
  };

  // A. The official SDK, connected account. It waits for an answer from the extension: if none
  // comes (no extension, closed popup) the operator must not be left staring at a spinner, so it
  // gives up after a while and the injected wallet (B) gets its turn.
  if (sdkWallet?.signMessage) {
    try {
      const signed = await attempt(() =>
        Promise.race([
          sdkWallet.signMessage({
            ...messageParams,
            accountIdentifier: { accountId: params.accountId },
          }),
          new Promise<never>((_, reject) =>
            setTimeout(() => reject(new Error("the wallet SDK did not answer in time")), 45000)
          ),
        ])
      );
      if (signed) return signed;
    } catch (err) {
      console.warn("Meteor signMessage failed:", err);
    }
  }

  // B. The injected extension.
  if (injected?.signMessage) {
    try {
      const signed = await attempt(() =>
        injected.signMessage({ ...messageParams, accountId: params.accountId })
      );
      if (signed) return signed;
    } catch (err) {
      console.warn("Injected signMessage failed:", err);
    }
  }

  throw new Error(
    "Your wallet could not sign the hardware declaration. Approve the signature request in your wallet extension and try again."
  );
}

/**
 * Ask the station for a registration proposal.
 *
 * The station is the one that knows the hardware and signs its side of the
 * declaration; the operator never writes that part.
 */
export async function requestRegistryProposal(params: {
  stationUrl: string;
  boardId: string;
  hardwareType?: string;
  endpoint: string;
  token?: string | null;
}): Promise<RegistryProposal> {
  const base = params.stationUrl.replace(/\/+$/, "");
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (params.token) headers.Authorization = `Bearer ${params.token}`;

  const res = await fetch(`${base}/v1/registry/proposal`, {
    method: "POST",
    headers,
    mode: "cors",
    body: JSON.stringify({
      board_id: params.boardId,
      hardware_type: params.hardwareType || "NVIDIA Jetson Edge Node",
      endpoint: params.endpoint,
    }),
  });

  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `The station refused the pairing (HTTP ${res.status}).`);
  }

  return await res.json();
}

/**
 * Hand the operator's signature to the station, which publishes it on chain.
 */
export async function publishRegistry(params: {
  stationUrl: string;
  proposal: RegistryProposal;
  operatorSignature: string;
  operatorPublicKey: string;
  token?: string | null;
}): Promise<{ ok: boolean; tx_hash?: string; explorer_url?: string; detail?: string }> {
  const base = params.stationUrl.replace(/\/+$/, "");
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (params.token) headers.Authorization = `Bearer ${params.token}`;

  const res = await fetch(`${base}/v1/registry/publish`, {
    method: "POST",
    headers,
    mode: "cors",
    body: JSON.stringify({
      declaration: params.proposal.declaration,
      station_signature: params.proposal.station_signature,
      station_pubkey: params.proposal.station_pubkey,
      operator_signature: params.operatorSignature,
      operator_pubkey: params.operatorPublicKey,
    }),
  });

  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(body?.detail || `The station could not publish the registration (HTTP ${res.status}).`);
  }
  return body;
}
