const { createHmac } = require("crypto");

const secret = process.env.DESK_AUTH_SECRET;
const accountId = process.argv[2];
if (!secret || !accountId) {
  console.error("Usage: DESK_AUTH_SECRET=<secret> node mint-test-session.cjs <near-account-id>");
  process.exit(1);
}
const now = Math.floor(Date.now() / 1000);

const payload = {
  sub: accountId,
  pk: "ed25519:test",
  role: "guest_fenced",
  is_owner: false,
  network: "testnet",
  iat: now,
  exp: now + 86400,
};

const sorted = {};
for (const key of Object.keys(payload).sort()) sorted[key] = payload[key];
const body = Buffer.from(JSON.stringify(sorted), "utf8").toString("base64url").replace(/=+$/, "");
const sig = createHmac("sha256", secret).update(body).digest("base64url").replace(/=+$/, "");
console.log(`${body}.${sig}`);
