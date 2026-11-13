"""
Board identity on NEAR testnet, end to end, with a wallet that is ours (a fresh Ed25519 key; its NEAR
implicit account is the hex of the key). The wallet signs exactly what Meteor would sign (NEP-413).

  pair the emulator to the wallet through the cloud  ->  the board has its own DID, controlled by the
  wallet  ->  register it in the registry contract (REAL testnet transaction)  ->  verify it from the
  chain alone with an independent verifier  ->  attacks that must fail.
"""
import base64
import hashlib
import json
import os
import struct
import sys
import time
import urllib.request

from harness import *
from chainkit import *

R = Results()
w, stranger = Wallet(), Wallet()
ME, TOK = w.account, mint(w.account)
print("test wallet:", ME, "\n")
call = lambda m, p, b=None, t=None, to=120: api(CLOUD, m, "/v1/relay" + p, t or TOK, b, to)

R.check("setup", "the emulator starts from the factory state", reset_board().get("state") == "unpaired")
code = api(BOARD, "POST", "/v1/setup/cloud/pair", TOK)[1]["code"]
s, claim = api(CLOUD, "POST", "/v1/pair/claim", TOK, {"code": code})
TOK = claim["token"]
for _ in range(25):
    if api(BOARD, "GET", "/v1/setup/cloud", TOK)[1].get("state") == "online": break
    time.sleep(1.5)
R.check("setup", "the board is paired to our wallet through the cloud", s == 200 and api(BOARD, "GET", "/v1/pair/status", TOK)[1].get("near_owner") == ME)
board_id = api(BOARD, "GET", "/v1/health", TOK)[1]["board_id"]

# ------------------------------------------------------------------------------ the board's DID
s, did = call("GET", "/near/agent/did")
board_account = did["id"].split(":")[-1]
R.check("did", "the board has its OWN DID (did:near:<64 hex>), not the gas-paying station's", s == 200 and len(board_account) == 64 and "neardesk-op" not in did["id"], did["id"][:40] + "...")
R.check("did", "the DID is controlled by our wallet", did["controller"] == [f"did:near:{ME}"], str(did["controller"])[:80])
vm = did["verificationMethod"][0]
R.check("did", "its verification key is the board's key and derives the DID", b58d(vm["publicKeyNear"].split(":")[1]).hex() == board_account and vm["publicKeyMultibase"].startswith("z"))
R.check("did", "it declares where the on-chain link lives (registry contract + owner)", any(x["type"] == "NearDeskHardwareRegistry" and x["serviceEndpoint"]["args"]["owner"] == ME for x in did["service"]))
R.check("did", "the board's key is not the shared station key", board_account != "neardesk-op-7708" and vm["publicKeyNear"] != api(CLOUD, "GET", "/v1/relay/near/account", TOK)[1].get("public_key", "x"))

s, ver = call("GET", "/near/agent/did/verify")
R.check("anchor", "before registering, the chain says: not registered", s == 200 and ver["anchored"] is False and ver["reason"] == "not_registered", ver.get("detail", "")[:80])

# ------------------------------------------------------------------------------ attack: only the owner may (re)register the board
s, prop_stranger = api(BOARD, "POST", "/v1/registry/proposal", mint(stranger.account), {"board_id": board_id, "hardware_type": "x", "endpoint": "http://x"})
R.check("attack", "a stranger on the LAN cannot even get a proposal that would re-assign the board", s == 403, f"HTTP {s}")

# ------------------------------------------------------------------------------ register on testnet, signing like Meteor would
call("POST", "/pair/claim", {"board_id": board_id, "ip_address": "cloud", "near_account": ME})
s, prop = call("POST", "/registry/proposal", {"board_id": board_id, "hardware_type": "NVIDIA Jetson Nano Developer Kit (4GB)", "endpoint": "cloud"})
decl = prop["declaration"]
R.check("register", "the proposal names the board's own key, DID and our wallet as owner", s == 200 and decl["owner"] == ME and decl["board_account"] == board_account and decl["board_did"] == did["id"] and prop["station_pubkey"] == decl["board_pubkey"])
sig = w.sign_nep413(prop["declaration_message"], bytes.fromhex(prop["operator_nonce"]), prop["operator_recipient"])
s, pub = call("POST", "/registry/publish", {"declaration": decl, "station_signature": prop["station_signature"], "station_pubkey": prop["station_pubkey"], "operator_signature": sig, "operator_pubkey": w.pub}, to=180)
R.check("register", "the registration lands on NEAR testnet (real transaction)", s == 200 and pub.get("ok") and pub.get("tx_hash"), (pub.get("explorer_url") or str(pub))[:110])
time.sleep(4)

# ------------------------------------------------------------------------------ verify from the chain alone
entries = chain_view(REGISTRY, "registrations_for", {"owner": ME})
mine = [e for e in entries if e["board_account"] == board_account]
R.check("anchor", "the contract holds one registration for our wallet and this board", len(mine) == 1 and mine[0]["active"])
checks = independent_verify(mine[0], ME) if mine else {}
for name, ok in checks.items():
    R.check("anchor-independent", f"independent reader: {name.replace('_', ' ')}", ok)
s, ver = call("GET", "/near/agent/did/verify")
R.check("anchor", "the board's own verifier agrees: anchored, every check passes", ver.get("anchored") is True and all(c["ok"] for c in ver["checks"]), f"{len(ver.get('checks', []))} checks, block {ver.get('registered_at_block')}")
s, vc = call("GET", "/near/agent/credential")
subj = json.dumps(vc["credentialSubject"], sort_keys=True).encode()
R.check("vc", "the verifiable credential is issued by the board and names our wallet as owner", vc["issuer"] == did["id"] and vc["credentialSubject"]["owner"] == f"did:near:{ME}")
R.check("vc", "…and its proof verifies with the board's key", verify_ed(bytes.fromhex(board_account), base64.b64decode(vc["proof"]["jws"]), subj))

# ------------------------------------------------------------------------------ the owner is the only one who can re-assign it
s, p2 = call("POST", "/registry/proposal", {"board_id": board_id, "hardware_type": "x", "endpoint": "cloud"}, t=mint(stranger.account))
R.check("attack", "a stranger cannot reach the board through the cloud at all", s == 404, f"HTTP {s}")

# ------------------------------------------------------------------------------ the contract itself refuses what it can check
station = api(BOARD, "GET", "/v1/near/account", TOK)[1]["account_id"]
att_board, att_wallet = Wallet(), Wallet()
now = int(time.time())
res = container_call(REGISTRY, "register", forge_registration(att_board, att_wallet, ME, station, "Impersonation000001", now))
R.check("contract", "an attacker cannot register a board under OUR implicit account with THEIR wallet key (rejected on chain)", res.get("ok") is False and "not the key of this implicit account" in json.dumps(res), str(res.get("error"))[:110])

res = container_call(REGISTRY, "register", forge_registration(att_board, att_wallet, att_wallet.account, station, board_id, now))
time.sleep(4)
R.check("contract", "reusing OUR board's serial with their own key registers THEIR board, not ours", res.get("ok") is True, "serial is only a label")
still = [e for e in chain_view(REGISTRY, "registrations_for", {"owner": ME}) if e["board_account"] == board_account]
R.check("contract", "…and OUR registration is untouched (the old design let this delete it)", len(still) == 1 and still[0]["active"])
container_call(REGISTRY, "deactivate", {"board_account": att_board.account})

old = json.loads(mine[0]["declaration"])
replay = {"declaration": mine[0]["declaration"], "station_signature": mine[0]["station_signature"], "station_pubkey": mine[0]["station_pubkey"],
          "operator_signature": mine[0]["operator_signature"], "operator_pubkey": mine[0]["operator_pubkey"], "operator_nonce": mine[0]["operator_nonce"], "operator_recipient": mine[0]["operator_recipient"]}
res = container_call(REGISTRY, "register", replay)
R.check("contract", "replaying our own signed declaration is rejected on chain (not newer)", res.get("ok") is False and "not newer" in json.dumps(res), str(res.get("error"))[:90])

wrong_contract = forge_registration(att_board, att_wallet, att_wallet.account, station, "WrongContract00001", now, recipient="other.testnet")
res = container_call(REGISTRY, "register", wrong_contract)
R.check("contract", "a signature made for another contract is rejected on chain", res.get("ok") is False, str(res.get("error"))[:90])

print("\nexplorer:", (pub.get("explorer_url") or ""))
reset_board()
ok = R.summary()
sys.exit(0 if ok else 1)
