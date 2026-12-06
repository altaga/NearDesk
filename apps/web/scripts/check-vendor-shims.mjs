// Pins the two replacement packages in vendor/ to what the originals (secp256k1@5.0.1 on elliptic and
// query-string@7.1.3) produced. The vectors were generated with those originals.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { KeyPairSecp256k1 } from "@near-js/crypto";
import queryString, { stringify } from "query-string";
import secp256k1 from "secp256k1";

const vectors = JSON.parse(readFileSync(new URL("./vendor-shim-vectors.json", import.meta.url), "utf8"));
const bytes = (hex) => new Uint8Array(Buffer.from(hex, "hex"));
const hex = (value) => Buffer.from(value).toString("hex");

for (const v of vectors.secp) {
  assert.equal(hex(secp256k1.publicKeyCreate(bytes(v.sk))), v.compressed);
  assert.equal(hex(secp256k1.publicKeyCreate(bytes(v.sk), false)), v.uncompressed);
  const signed = secp256k1.ecdsaSign(bytes(v.msg), bytes(v.sk));
  assert.equal(hex(signed.signature), v.signature);
  assert.equal(signed.recid, v.recid);
  assert.equal(secp256k1.ecdsaVerify(signed.signature, bytes(v.msg), bytes(v.uncompressed)), true);
  const tampered = signed.signature.slice();
  tampered[40] ^= 1;
  assert.equal(secp256k1.ecdsaVerify(tampered, bytes(v.msg), bytes(v.uncompressed)), false);
}
assert.throws(() => secp256k1.publicKeyCreate(new Uint8Array(32)));

// The path the wallet SDK takes, through @near-js/crypto.
const pair = KeyPairSecp256k1.fromRandom();
const digest = bytes(vectors.secp[0].msg);
assert.equal(pair.verify(digest, pair.sign(digest).signature), true);

for (const { input, output } of vectors.query) {
  assert.equal(stringify(input), output);
  assert.equal(queryString.stringify(input), output);
}
console.log(`vendor shims: ${vectors.secp.length} secp256k1 and ${vectors.query.length} query-string vectors MATCH`);
