/**
 * NEP-413 signature verification, isomorphic (browser + Node).
 *
 * NEAR wallets do NOT sign the message bytes. The NEP-413 payload is built
 * with Borsh and signed through a domain tag:
 *
 *     payload = u32_le(2^31 + 413) || borsh(Payload{
 *         message: string,
 *         nonce: [u8; 32],
 *         recipient: string,
 *         callbackUrl: Option<String>,
 *     })
 *     digest = sha256(payload)
 *     signature = ed25519_sign(digest)
 *
 * The `callbackUrl` is `Option<String>`: Meteor signs it as `None`, other
 * wallets (MyNearWallet) include the page URL. Both are tried here.
 *
 * The signature arrives base64 encoded and the public key as
 * `ed25519:<base58>`.
 *
 * This module is the single source of truth for the browser and the server:
 * if they disagree byte for byte, the server rejects a perfectly valid
 * signature. The implementation is checked against the official NEP-413 test
 * vectors (the ones the NEAR spec carries).
 *
 * A few older framings are also accepted as a fallback for signers that do
 * not follow the spec exactly. They all bind the same challenge and the same
 * key, so accepting them does not weaken the verification.
 */

import bs58 from "bs58";
import nacl from "tweetnacl";

/** 2^31 + 413, the NEP-413 domain separation tag. */
export const NEP413_TAG = 2147484061;

export function base58Decode(value: string): Uint8Array {
  return new Uint8Array(bs58.decode(value));
}

/** Base64 or base64url -> bytes. Tolerates missing padding. */
export function base64ToBytes(value: string): Uint8Array {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - (normalized.length % 4)) % 4);
  const binary = atob(padded);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
  return out;
}

export function utf8ToBytes(value: string): Uint8Array {
  return new TextEncoder().encode(value);
}

export async function sha256(data: Uint8Array): Promise<Uint8Array> {
  const digest = await globalThis.crypto.subtle.digest(
    "SHA-256",
    data as unknown as BufferSource
  );
  return new Uint8Array(digest);
}

/** Strip the `ed25519:` prefix and base58-decode to the 32 raw key bytes. */
export function decodeNearPublicKey(publicKey: string): Uint8Array | null {
  try {
    const raw = base58Decode(publicKey.replace(/^ed25519:/, "").trim());
    return raw.length === 32 ? raw : null;
  } catch {
    return null;
  }
}

/**
 * Decode a signature.
 *
 * Wallets send base64; some send base64url or hex. Anything that is not 64
 * bytes is not an Ed25519 signature.
 */
export function decodeSignature(signature: string): Uint8Array | null {
  const raw = signature.trim();
  if (!raw) return null;

  if (raw.length === 128 && /^[0-9a-fA-F]+$/.test(raw)) {
    const out = new Uint8Array(64);
    for (let i = 0; i < 64; i++) {
      out[i] = parseInt(raw.slice(i * 2, i * 2 + 2), 16);
    }
    return out;
  }

  try {
    const bytes = base64ToBytes(raw);
    return bytes.length === 64 ? bytes : null;
  } catch {
    return null;
  }
}

function concat(...parts: Uint8Array[]): Uint8Array {
  const total = parts.reduce((sum, part) => sum + part.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

/** Borsh u32, little endian. */
function u32le(value: number): Uint8Array {
  const out = new Uint8Array(4);
  new DataView(out.buffer).setUint32(0, value, true);
  return out;
}

/** Borsh string: u32 length + utf8 bytes. */
function borshString(value: string): Uint8Array {
  const bytes = utf8ToBytes(value);
  return concat(u32le(bytes.length), bytes);
}

/**
 * The NEP-413 payload, ready to be hashed.
 *
 * `callbackUrl: null` means `Option::None` (one zero byte), which is what
 * Meteor signs.
 */
export function nep413BorshPayload(params: {
  message: string;
  nonce: Uint8Array;
  recipient: string;
  callbackUrl?: string | null;
}): Uint8Array {
  const parts: Uint8Array[] = [
    u32le(NEP413_TAG),
    borshString(params.message),
    params.nonce,
    borshString(params.recipient),
  ];

  if (params.callbackUrl === null || params.callbackUrl === undefined) {
    parts.push(new Uint8Array([0]));
  } else {
    parts.push(new Uint8Array([1]), borshString(params.callbackUrl));
  }

  return concat(...parts);
}

export type SignatureMode = "nep413" | "nep413-callback";

export interface SignatureCheck {
  valid: boolean;
  mode?: SignatureMode;
}

/**
 * Verify a NEP-413 signature over the challenge.
 *
 * Strict by design: only the payload the NEP-413 spec defines is accepted
 * (domain tag + Borsh{message, nonce[32], recipient, callbackUrl}). There is
 * no raw-message, hash-only or recipient-less fallback: those would let a
 * signature made for another purpose or another audience log in here.
 *
 * `callbackUrls` are the candidate values of the optional `callbackUrl`
 * field; `null` (Meteor) is always tried.
 */
export async function verifyNearSignature(params: {
  message: string;
  nonceBytes?: Uint8Array;
  nonceText?: string;
  recipient?: string;
  callbackUrls?: (string | null)[];
  publicKey: string;
  signature: string;
}): Promise<SignatureCheck> {
  const { message, nonceBytes, recipient, callbackUrls, publicKey, signature } = params;

  const keyBytes = decodeNearPublicKey(publicKey);
  if (!keyBytes) return { valid: false };

  const signatureBytes = decodeSignature(signature);
  if (!signatureBytes) return { valid: false };

  if (!nonceBytes || nonceBytes.length !== 32 || !recipient) return { valid: false };

  const candidates: Array<string | null> = [null];
  for (const value of callbackUrls || []) {
    if (!candidates.includes(value)) candidates.push(value);
  }

  for (const callbackUrl of candidates) {
    const digest = await sha256(
      nep413BorshPayload({ message, nonce: nonceBytes, recipient, callbackUrl })
    );
    try {
      if (nacl.sign.detached.verify(digest, signatureBytes, keyBytes)) {
        return { valid: true, mode: callbackUrl === null ? "nep413" : "nep413-callback" };
      }
    } catch {
      /* not a valid signature for this payload */
    }
  }
  return { valid: false };
}
