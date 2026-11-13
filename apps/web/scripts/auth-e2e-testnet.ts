/**
 * End to end sign-in check against the real NEAR testnet chain.
 *
 *   npx tsx scripts/auth-e2e-testnet.ts
 *
 * Calls the real route handlers (challenge -> verify) and signs with the
 * desk node key from ../../secrets.env, then proves the negative cases:
 * replay, tampered challenge, raw signature, wrong network.
 * Nothing is printed from the secrets.
 */
import fs from "fs";
import path from "path";
import nacl from "tweetnacl";
import bs58 from "bs58";
import { createHash } from "crypto";

function loadEnv(file: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const m = line.match(/^([A-Z0-9_]+)=(.*)$/);
    if (m) out[m[1]] = m[2].trim().replace(/^["']|["']$/g, "");
  }
  return out;
}

const env = loadEnv(path.resolve(__dirname, "../../../secrets.env"));
process.env.DESK_AUTH_SECRET = env.DESK_AUTH_SECRET;
process.env.NEAR_NETWORK = "testnet";
delete process.env.DESK_API_URL;
delete process.env.NEXT_PUBLIC_DESK_API_URL;

let failed = 0;
function check(name: string, ok: boolean, extra = "") {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? "  " + extra : ""}`);
  if (!ok) failed++;
}

async function main() {
  const { POST: challengePOST } = await import("../src/app/v1/auth/wallet/challenge/route");
  const { POST: verifyPOST } = await import("../src/app/v1/auth/wallet/verify/route");
  const { GET: sessionGET } = await import("../src/app/v1/auth/wallet/session/route");
  const { nep413BorshPayload, base64ToBytes } = await import("../src/lib/nep413");

  const account = env.NEAR_ACCOUNT_ID;
  const secretKey = bs58.decode(env.NEAR_PRIVATE_KEY.replace(/^ed25519:/, ""));
  const kp = secretKey.length === 64 ? nacl.sign.keyPair.fromSecretKey(secretKey) : nacl.sign.keyPair.fromSeed(secretKey);
  const publicKey = "ed25519:" + bs58.encode(Buffer.from(kp.publicKey));
  const sha = (b: Uint8Array) => new Uint8Array(createHash("sha256").update(b).digest());

  const json = (body: unknown) =>
    new Request("https://neardesk.test/v1/x", {
      method: "POST",
      headers: { "content-type": "application/json", host: "neardesk.test" },
      body: JSON.stringify(body),
    });

  const getChallenge = async () => (await (await challengePOST(json({}))).json()) as any;
  const signNep413 = (chal: any) =>
    Buffer.from(
      nacl.sign.detached(
        sha(
          nep413BorshPayload({
            message: chal.challenge,
            nonce: base64ToBytes(chal.sign_nonce),
            recipient: chal.recipient,
            callbackUrl: null,
          })
        ),
        kp.secretKey
      )
    ).toString("base64");

  const body = (chal: any, signature: string, over: Record<string, unknown> = {}) => ({
    account_id: account,
    public_key: publicKey,
    signature,
    nonce: chal.nonce,
    sign_nonce: chal.sign_nonce,
    timestamp: chal.timestamp,
    tag: chal.tag,
    network: "testnet",
    ...over,
  });

  // 1. Happy path against the real chain
  const c1 = await getChallenge();
  check("challenge carries an HMAC tag", typeof c1.tag === "string" && c1.tag.length > 20);
  const r1 = await verifyPOST(json(body(c1, signNep413(c1))));
  const v1 = (await r1.json()) as any;
  check("valid NEP-413 sign-in with a real on-chain FullAccess key", r1.status === 200 && v1.verified === true, `status=${r1.status} role=${v1.role ?? v1.detail}`);

  if (v1.token) {
    const s = await sessionGET(
      new Request("https://neardesk.test/v1/auth/wallet/session", { headers: { authorization: `Bearer ${v1.token}` } })
    );
    const sj = (await s.json()) as any;
    check("issued session token validates", s.status === 200 && sj.account_id === account);
    const forged = v1.token.slice(0, -3) + "AAA";
    const s2 = await sessionGET(
      new Request("https://neardesk.test/x", { headers: { authorization: `Bearer ${forged}` } })
    );
    check("forged token rejected", s2.status === 401);
  }

  // 2. Replay of the same signed challenge
  const r2 = await verifyPOST(json(body(c1, signNep413(c1))));
  check("replay of a used challenge rejected", r2.status === 401, `status=${r2.status}`);

  // 3. A challenge the server never issued (client invents its own nonce)
  const fake: any = { ...(await getChallenge()), nonce: "0".repeat(32) };
  const r3 = await verifyPOST(json(body(fake, signNep413(fake))));
  check("self-made challenge rejected (bad HMAC tag)", r3.status === 401, `status=${r3.status}`);

  // 4. Raw signature over the message
  const c4 = await getChallenge();
  const rawSig = Buffer.from(nacl.sign.detached(new TextEncoder().encode(c4.challenge), kp.secretKey)).toString("base64");
  const r4 = await verifyPOST(json(body(c4, rawSig)));
  check("raw (non NEP-413) signature rejected", r4.status === 401, `status=${r4.status}`);

  // 5. Wrong network
  const c5 = await getChallenge();
  const r5 = await verifyPOST(json(body(c5, signNep413(c5), { network: "mainnet" })));
  check("network mismatch rejected", r5.status === 400, `status=${r5.status}`);

  // 6. Right signature, but someone else's account
  const c6 = await getChallenge();
  const r6 = await verifyPOST(json(body(c6, signNep413(c6), { account_id: "near" })));
  check("valid signature for an account that does not own the key rejected", r6.status === 401, `status=${r6.status}`);

  process.exit(failed ? 1 : 0);
}

main().catch((e) => {
  console.error("ERROR", e);
  process.exit(2);
});
