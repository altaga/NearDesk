// Stands in for the `secp256k1` npm package, whose pure-JS path is `elliptic` (unpatched advisory
// GHSA-848j-6mx2-7j84). Only what @meteorwallet/sdk and @near-js/crypto call is provided; anything
// else is absent on purpose. Behaviour is pinned by scripts/check-secp256k1-vectors.mjs.
import { secp256k1 as curve } from "@noble/curves/secp256k1.js";

// Messages are already 32-byte digests, as in libsecp256k1: never hash them again.
const RAW = { prehash: false };

function bytes(value, length, name) {
  if (!(value instanceof Uint8Array) || value.length !== length) {
    throw new Error(`Expected ${name} to be a Uint8Array with length ${length}`);
  }
  // A plain view: noble refuses some Uint8Array subclasses coming from other realms.
  return new Uint8Array(value);
}

export function publicKeyCreate(secretKey, compressed = true) {
  return curve.getPublicKey(bytes(secretKey, 32, "private key"), compressed);
}

export function ecdsaSign(message, secretKey) {
  const out = curve.sign(bytes(message, 32, "message"), bytes(secretKey, 32, "private key"), {
    ...RAW,
    format: "recovered",
  });
  return { signature: out.slice(1), recid: out[0] };
}

export function ecdsaVerify(signature, message, publicKey) {
  if (!(publicKey instanceof Uint8Array)) throw new Error("Expected public key to be a Uint8Array");
  const key = new Uint8Array(publicKey);
  if (!curve.utils.isValidPublicKey(key, key.length === 33)) throw new Error("Public Key could not be parsed");
  return curve.verify(bytes(signature, 64, "signature"), bytes(message, 32, "message"), key, RAW);
}

export default { publicKeyCreate, ecdsaSign, ecdsaVerify };
