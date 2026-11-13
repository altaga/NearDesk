/**
 * Registry reader self test (offline): a registration is listed only if the board AND the owner's own
 * wallet signed it. Run: npx tsx scripts/registry-selftest.ts
 */
import nacl from "tweetnacl";
import bs58 from "bs58";
import { createHash } from "crypto";
import { nep413BorshPayload } from "../src/lib/nep413";
import { verifyChainEntry } from "../src/lib/server/registry";

let failed = 0;
const check = (name: string, ok: boolean, extra = "") => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? "  " + extra : ""}`);
  if (!ok) failed++;
};

import { REGISTRY_CONTRACT_ID } from "../src/lib/server/registry";
const RECIPIENT = REGISTRY_CONTRACT_ID;
const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");
const near = (pk: Uint8Array) => "ed25519:" + bs58.encode(Buffer.from(pk));
const sha = (b: Uint8Array) => new Uint8Array(createHash("sha256").update(b).digest());

function entry(opts: { owner?: string; operator?: nacl.SignKeyPair; boardSigner?: nacl.SignKeyPair; tamper?: Record<string, unknown> } = {}) {
  const board = nacl.sign.keyPair();
  const wallet = nacl.sign.keyPair();
  const owner = opts.owner ?? hex(wallet.publicKey);
  const nonce = nacl.randomBytes(32);
  const declaration: Record<string, unknown> = {
    kind: "neardesk.hardware.declaration.v2", board_id: "JetsonNano00000001", owner, board_pubkey: near(board.publicKey),
    board_account: hex(board.publicKey), board_did: `did:near:${hex(board.publicKey)}`, station: "relayer.testnet",
    hardware_type: "jetson", endpoint: "x", network: "testnet", issued_at: 1, operator_nonce: hex(nonce), operator_recipient: RECIPIENT,
    ...(opts.tamper || {}),
  };
  const text = JSON.stringify(Object.fromEntries(Object.entries(declaration).sort(([a], [b]) => (a < b ? -1 : 1))));
  const signer = opts.boardSigner ?? board;
  const operator = opts.operator ?? wallet;
  const digest = sha(nep413BorshPayload({ message: text, nonce, recipient: RECIPIENT, callbackUrl: null }));
  return {
    owner,
    walletPub: near(wallet.publicKey),
    e: {
      board_account: hex(board.publicKey), board_pubkey: near(board.publicKey),
      board_id: "JetsonNano00000001", owner, station: "relayer.testnet", hardware_type: "jetson", endpoint: "x", network: "testnet",
      declaration: text, station_signature: hex(nacl.sign.detached(Buffer.from(text), signer.secretKey)), station_pubkey: near(board.publicKey),
      operator_signature: hex(nacl.sign.detached(digest, operator.secretKey)), operator_pubkey: near(operator.publicKey),
      operator_nonce: hex(nonce), operator_recipient: RECIPIENT, registered_at: 1, active: true,
    },
  };
}

async function main() {
  const ok = entry();
  check("a registration signed by the board and by the owner's own wallet is listed", (await verifyChainEntry(ok.e, ok.owner)).ok);

  // THE ATTACK: someone registers their own board under a victim's account, signing with their own key
  const victim = nacl.sign.keyPair();
  const attacker = entry({ owner: hex(victim.publicKey) });
  const v = await verifyChainEntry(attacker.e, hex(victim.publicKey));
  check("a board registered under somebody else's account (signed by the attacker's own key) is NOT listed", !v.ok && /not the owner/.test((v as any).reason), (v as any).reason);

  const stranger = nacl.sign.keyPair();
  const forged = entry({ operator: stranger });
  check("a stranger's wallet signing for the owner is rejected", !(await verifyChainEntry(forged.e, forged.owner)).ok);

  const other = nacl.sign.keyPair();
  const gas = entry({ boardSigner: other });
  check("a declaration not signed by the board's own key is rejected", !(await verifyChainEntry(gas.e, gas.owner)).ok);

  const swapped = entry();
  check("a registration for a different owner is rejected", !(await verifyChainEntry(swapped.e, "someone-else.testnet")).ok);

  const inconsistent = entry({ tamper: { board_account: "00".repeat(32) } });
  check("an inconsistent board identity is rejected", !(await verifyChainEntry(inconsistent.e, inconsistent.owner)).ok);

  const named = entry({ owner: "alice.testnet" });
  check("a named owner: its FullAccess key on chain is accepted", (await verifyChainEntry(named.e, "alice.testnet", async () => [named.walletPub])).ok);
  check("a named owner: a key that is not on chain is rejected", !(await verifyChainEntry(named.e, "alice.testnet", async () => [near(nacl.sign.keyPair().publicKey)])).ok);
  const unreadable = await verifyChainEntry(named.e, "alice.testnet", async () => null);
  check("a named owner: if the chain cannot be read the answer is 'unknown', not 'no board'", !unreadable.ok && (unreadable as any).unreadable === true);

  const tampered = entry();
  const d = JSON.parse(tampered.e.declaration);
  d.endpoint = "evil";
  tampered.e.declaration = JSON.stringify(d);
  check("a declaration changed after signing is rejected", !(await verifyChainEntry(tampered.e, tampered.owner)).ok);

  const foreign = entry({ tamper: { operator_recipient: "some-other-contract.testnet" } });
  check("a signature made for another contract is rejected", !(await verifyChainEntry(foreign.e, foreign.owner)).ok);

  process.exit(failed ? 1 : 0);
}

main();
