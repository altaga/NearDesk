const { createHmac } = require("crypto");

const secret = process.env.DESK_AUTH_SECRET || "neardesk_local_secret";
const accountId = process.argv[2] || "a69d770c221f3f4b9ed0dc913a201940a355deeceb112a55b340a5cf30ee1ed6";
const now = Math.floor(Date.now() / 1000);

const payload = {
  sub: accountId,
  pk: "ed25519:CDPwZWW3XUmHroasb9GKj2xXHJvHCqvoKfyk5wXSgujT",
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
