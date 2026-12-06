// /judges sessions are signed with their own secret and never open anything else.
// Run: npm run test:sandbox-session
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";

process.env.DESK_AUTH_SECRET = "desk-secret-0123456789abcdef-desk";
process.env.SANDBOX_AUTH_SECRET = "sandbox-secret-0123456789abcdef-sb";
const { issueSessionToken, verifySessionToken, sandboxSecret } = await import("../src/lib/server/session.ts");

const ACCOUNT = "c".repeat(64);
const mint = (role, isOwner = false) => issueSessionToken({ accountId: ACCOUNT, publicKey: "", role, isOwner, network: "mainnet" });
const resign = (token, secret, patch) => {
  const body = JSON.parse(Buffer.from(token.split(".")[0], "base64url").toString());
  const next = Buffer.from(JSON.stringify(Object.fromEntries(Object.entries({ ...body, ...patch }).sort()))).toString("base64url");
  return `${next}.${createHmac("sha256", secret).update(next).digest("base64url")}`;
};

// A sandbox token verifies, and its visitor owns the throwaway board only.
{
  const payload = verifySessionToken(mint("judge_sandbox"));
  assert.equal(payload?.role, "judge_sandbox");
  assert.equal(payload?.is_owner, true);
}

// The two keys never cross: an operator signed with the sandbox secret, or a sandbox signed with the desk secret, is nobody.
{
  const operator = mint("operator_owner", true);
  assert.equal(verifySessionToken(operator)?.role, "operator_owner");
  assert.equal(verifySessionToken(resign(operator, process.env.SANDBOX_AUTH_SECRET, {})), null);
  assert.equal(verifySessionToken(resign(mint("judge_sandbox"), process.env.DESK_AUTH_SECRET, {})), null);
}

// Changing the role of a token without the matching secret does not work either way.
{
  const sandbox = mint("judge_sandbox");
  assert.equal(verifySessionToken(resign(sandbox, process.env.SANDBOX_AUTH_SECRET, { role: "operator_owner" })), null);
  const operator = mint("operator_owner", true);
  assert.equal(verifySessionToken(resign(operator, process.env.DESK_AUTH_SECRET, { role: "judge_sandbox" })), null);
}

// Without a real, separate sandbox secret /judges is off: nothing is minted and nothing verifies.
{
  const sandbox = mint("judge_sandbox");
  for (const secret of ["", "short", "neardesk_local_secret", process.env.DESK_AUTH_SECRET]) {
    process.env.SANDBOX_AUTH_SECRET = secret;
    assert.equal(sandboxSecret(), null);
    assert.equal(verifySessionToken(sandbox), null);
    assert.throws(() => mint("judge_sandbox"));
  }
}

console.log("sandbox session ok");
