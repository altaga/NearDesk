/**
 * Sign-in self test (no network, no wallet).
 *
 *   npx tsx scripts/auth-selftest.ts
 *
 * Checks that the web verifier agrees byte for byte with the API's NEP-413
 * digest, that it is strict, and that challenge tags and sessions fail closed.
 */
import nacl from "tweetnacl";
import bs58 from "bs58";
import { createHash } from "crypto";
import {
  nep413BorshPayload,
  verifyNearSignature,
  base64ToBytes,
} from "../src/lib/nep413";

let failed = 0;
function check(name: string, ok: boolean) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}`);
  if (!ok) failed++;
}

async function main() {
  const message = "NearDesk Sovereign Auth\nNonce: abc\nTimestamp: 1";
  const nonce = new Uint8Array(32).fill(1);
  const recipient = "neardesk-auth";

  // Same digest the Python side computes (app/auth/near_auth.py nep413_digest)
  const digest = createHash("sha256")
    .update(nep413BorshPayload({ message, nonce, recipient, callbackUrl: null }))
    .digest("hex");
  check("digest matches API's reference bytes", digest === process.env.PY_DIGEST);

  const kp = nacl.sign.keyPair();
  const publicKey = "ed25519:" + bs58.encode(Buffer.from(kp.publicKey));
  const sign = (payload: Uint8Array) =>
    Buffer.from(nacl.sign.detached(payload, kp.secretKey)).toString("base64");
  const sha = (b: Uint8Array) => new Uint8Array(createHash("sha256").update(b).digest());

  const good = sign(sha(nep413BorshPayload({ message, nonce, recipient, callbackUrl: null })));
  const ok = await verifyNearSignature({ message, nonceBytes: nonce, recipient, publicKey, signature: good });
  check("valid NEP-413 signature accepted", ok.valid && ok.mode === "nep413");

  const raw = sign(new TextEncoder().encode(message));
  check(
    "raw signature over the message rejected",
    !(await verifyNearSignature({ message, nonceBytes: nonce, recipient, publicKey, signature: raw })).valid
  );

  const hashed = sign(sha(new TextEncoder().encode(message)));
  check(
    "hash-only signature rejected",
    !(await verifyNearSignature({ message, nonceBytes: nonce, recipient, publicKey, signature: hashed })).valid
  );

  const otherAudience = sign(sha(nep413BorshPayload({ message, nonce, recipient: "other-dapp", callbackUrl: null })));
  check(
    "signature for another audience rejected",
    !(await verifyNearSignature({ message, nonceBytes: nonce, recipient, publicKey, signature: otherAudience })).valid
  );

  check(
    "missing recipient rejected",
    !(await verifyNearSignature({ message, nonceBytes: nonce, publicKey, signature: good })).valid
  );
  check(
    "short nonce rejected",
    !(await verifyNearSignature({ message, nonceBytes: nonce.slice(0, 16), recipient, publicKey, signature: good })).valid
  );
  check("base64 helper sane", base64ToBytes("AQID").length === 3);

  // ---- server-side: challenge tag and session secret fail closed
  process.env.DESK_AUTH_SECRET = "selftest-secret-that-is-long-enough-1";
  const s = await import("../src/lib/server/session");
  const params = { nonce: "n1", signNonce: "s1", timestamp: 100 };
  const tag = s.challengeTag(params);
  check("challenge tag verifies", s.challengeTagValid(params, tag));
  check("tag rejects a changed nonce", !s.challengeTagValid({ ...params, nonce: "n2" }, tag));
  check("tag rejects a changed timestamp", !s.challengeTagValid({ ...params, timestamp: 101 }, tag));
  check("tag rejects empty", !s.challengeTagValid(params, ""));

  const token = s.issueSessionToken({ accountId: "a.testnet", publicKey: "ed25519:x", role: "operator_owner", isOwner: true });
  check("session token verifies", s.verifySessionToken(token)?.sub === "a.testnet");
  const [b, sig] = token.split(".");
  check("tampered session rejected", s.verifySessionToken(b + "." + sig.slice(0, -2) + "AA") === null);

  for (const weak of ["", "neardesk_local_secret", "short"]) {
    process.env.DESK_AUTH_SECRET = weak;
    let threw = false;
    try {
      s.issueSessionToken({ accountId: "a.testnet", publicKey: "ed25519:x" });
    } catch {
      threw = true;
    }
    check(`weak secret "${weak}" refuses to issue`, threw);
  }

  process.exit(failed ? 1 : 0);
}

main();
