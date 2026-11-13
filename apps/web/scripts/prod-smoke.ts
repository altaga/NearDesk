/**
 * Production smoke test: real NEP-413 sign-in against the chain, and the registry read.
 *   npx tsx scripts/prod-smoke.ts [https://neardesk.vercel.app]
 * Signs with the desk station key from ../../secrets.env (a real FullAccess key of a real testnet
 * account) and prints no secrets.
 */
import fs from "fs";
import path from "path";
import nacl from "tweetnacl";
import bs58 from "bs58";
import { createHash, createHmac } from "crypto";
import { nep413BorshPayload, base64ToBytes } from "../src/lib/nep413";

const BASE = process.argv[2] || "https://neardesk.vercel.app";
const env: Record<string, string> = {};
for (const line of fs.readFileSync(path.resolve(__dirname, "../../../secrets.env"), "utf8").split(/\r?\n/)) {
  const m = line.match(/^([A-Z0-9_]+)=(.*)$/);
  if (m) env[m[1]] = m[2].trim().replace(/^["']|["']$/g, "");
}

let failed = 0;
const check = (name: string, ok: boolean, extra = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? "  " + extra : ""}`);
  if (!ok) failed++;
};
const sha = (b: Uint8Array) => new Uint8Array(createHash("sha256").update(b).digest());
const post = async (route: string, body: unknown, token?: string) => {
  const res = await fetch(BASE + route, {
    method: "POST",
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(body),
  });
  return { status: res.status, data: (await res.json().catch(() => ({}))) as any };
};

async function main() {
  // Production runs on one network. On mainnet the smoke test signs in as the registry account (a real FullAccess key).
  const network = process.env.SMOKE_NETWORK === "mainnet" ? "mainnet" : "testnet";
  const account = network === "mainnet" ? env.MAINNET_REGISTRY_ACCOUNT_ID : env.NEAR_ACCOUNT_ID;
  const secret = bs58.decode((network === "mainnet" ? env.MAINNET_REGISTRY_PRIVATE_KEY : env.NEAR_PRIVATE_KEY).replace(/^ed25519:/, ""));
  const kp = secret.length === 64 ? nacl.sign.keyPair.fromSecretKey(secret) : nacl.sign.keyPair.fromSeed(secret);
  const publicKey = "ed25519:" + bs58.encode(Buffer.from(kp.publicKey));

  // 1. sign-in with a real signature, checked against the chain by the production server
  const chal = (await post("/v1/auth/wallet/challenge", {})).data;
  check("production issues an HMAC-tagged challenge", typeof chal.tag === "string" && chal.network === network);
  const signature = Buffer.from(
    nacl.sign.detached(
      sha(nep413BorshPayload({ message: chal.challenge, nonce: base64ToBytes(chal.sign_nonce), recipient: chal.recipient, callbackUrl: null })),
      kp.secretKey
    )
  ).toString("base64");
  const verify = await post("/v1/auth/wallet/verify", {
    account_id: account, public_key: publicKey, signature, nonce: chal.nonce, sign_nonce: chal.sign_nonce,
    timestamp: chal.timestamp, tag: chal.tag, network,
  });
  check("real NEP-413 sign-in is verified against the chain in production (RPC fallback works)", verify.status === 200 && verify.data.verified === true, `status=${verify.status} ${verify.data.detail || ""}`);
  const token = verify.data.token as string;

  // 2. the session works, and a forged one does not
  const me = await fetch(BASE + "/v1/auth/wallet/session", { headers: { authorization: `Bearer ${token}` } });
  check("the session issued in production validates", me.status === 200);
  const forged = await fetch(BASE + "/v1/auth/wallet/session", { headers: { authorization: `Bearer ${token.slice(0, -3)}AAA` } });
  check("a forged session is rejected", forged.status === 401);

  // 3. the registry is read from the v2 contract (the station account owns no board: empty, not an error)
  const reg = await fetch(BASE + "/v1/registry", { headers: { authorization: `Bearer ${token}` } });
  const regBody: any = await reg.json().catch(() => ({}));
  check("the registry route reads the v2 contract from the chain", reg.status === 200 && Array.isArray(regBody.boards) && !regBody.chain_error, `status=${reg.status} boards=${regBody.boards?.length}`);

  // 4. cloud: budget ledger and the retired endpoint
  const budget = await fetch(BASE + "/v1/budget", { headers: { authorization: `Bearer ${token}` } });
  check("the cloud ledger answers through the web", budget.status === 200);
  const retired = await post("/v1/auth/sign_challenge", { account_id: account, nonce: "x" });
  check("the retired node-key endpoint stays closed", retired.status === 404);

  process.exit(failed ? 1 : 0);
}

main();
