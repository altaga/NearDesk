// Validate the NEP-413 (Borsh) implementation against the official test
// vectors from the NEAR spec (near-api-rs signer tests).
import nacl from "tweetnacl";
import seedPhrase from "near-seed-phrase";
import bs58 from "bs58";

const { parseSeedPhrase } = seedPhrase;

const TAG = 2147484061; // 2^31 + 413

function u32le(value) {
  const out = new Uint8Array(4);
  new DataView(out.buffer).setUint32(0, value, true);
  return out;
}
function utf8(value) {
  return new TextEncoder().encode(value);
}
function concat(...parts) {
  const total = parts.reduce((sum, part) => sum + part.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}
function borshString(value) {
  const bytes = utf8(value);
  return concat(u32le(bytes.length), bytes);
}
function borshPayload(message, nonce, recipient, callbackUrl) {
  const parts = [u32le(TAG), borshString(message), nonce, borshString(recipient)];
  if (callbackUrl === null || callbackUrl === undefined) {
    parts.push(new Uint8Array([0]));
  } else {
    parts.push(new Uint8Array([1]), borshString(callbackUrl));
  }
  return concat(...parts);
}
async function sha256(bytes) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
}

const parsed = parseSeedPhrase(
  "fatal edge jacket cash hard pass gallery fabric whisper size rain biology"
);
const secret = new Uint8Array(
  bs58.decode(parsed.secretKey.replace(/^ed25519:/, ""))
);
const nonce = new Uint8Array(
  Buffer.from("KNV0cOpvJ50D5vfF9pqWom8wo2sliQ4W+Wa7uZ3Uk6Y=", "base64")
);

console.log("public key:", parsed.publicKey);

const digestNone = await sha256(
  borshPayload("Hello NEAR!", nonce, "example.near", null)
);
const sigNone = Buffer.from(
  nacl.sign.detached(digestNone, secret)
).toString("base64");
const meteorExpected =
  "NnJgPU1Ql7ccRTITIoOVsIfElmvH1RV7QAT4a9Vh6ShCOnjIzRwxqX54JzoQ/nK02p7VBMI2vJn48rpImIJwAw==";
console.log(
  "meteor vector (callback=None):",
  sigNone === meteorExpected ? "MATCH" : "MISMATCH"
);
if (sigNone !== meteorExpected) console.log("  got:", sigNone);

const digestCb = await sha256(
  borshPayload("Hello NEAR!", nonce, "example.near", "http://localhost:3000")
);
const sigCb = Buffer.from(
  nacl.sign.detached(digestCb, secret)
).toString("base64");
const mnwExpected =
  "zzZQ/GwAjrZVrTIFlvmmQbDQHllfzrr8urVWHaRt5cPfcXaCSZo35c5LDpPpTKivR6BxLyb3lcPM0FfCW5lcBQ==";
console.log(
  "mnw vector (callback=localhost):",
  sigCb === mnwExpected ? "MATCH" : "MISMATCH"
);
if (sigCb !== mnwExpected) console.log("  got:", sigCb);

process.exit(sigNone === meteorExpected && sigCb === mnwExpected ? 0 : 1);
