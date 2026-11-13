"""Chain helpers for the identity tests: base58, NEP-413, a wallet we control, and an independent registry verifier."""
import base64
import hashlib
import json
import struct
import urllib.request

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.exceptions import InvalidSignature

# ----------------------------------------------------------------------------- tiny base58 + NEP-413
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58e(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def b58d(text: str) -> bytes:
    n = 0
    for c in text:
        n = n * 58 + _B58.index(c)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\0" * (len(text) - len(text.lstrip("1"))) + raw


def borsh_str(s: str) -> bytes:
    b = s.encode()
    return struct.pack("<I", len(b)) + b


def nep413_digest(message: str, nonce: bytes, recipient: str) -> bytes:
    return hashlib.sha256(struct.pack("<I", 2147484061) + borsh_str(message) + nonce + borsh_str(recipient) + b"\x00").digest()


class Wallet:
    """A NEAR wallet we control: what Meteor holds for a user, here for a test account."""

    def __init__(self):
        self.priv = ed25519.Ed25519PrivateKey.generate()
        self.raw = self.priv.public_key().public_bytes_raw()
        self.account = self.raw.hex()                      # NEAR implicit account id
        self.pub = "ed25519:" + b58e(self.raw)

    def sign_nep413(self, message: str, nonce: bytes, recipient: str) -> str:
        return self.priv.sign(nep413_digest(message, nonce, recipient)).hex()


def verify_ed(pub_raw: bytes, sig: bytes, msg: bytes) -> bool:
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(pub_raw).verify(sig, msg)
        return True
    except (InvalidSignature, ValueError):
        return False


REGISTRY = "registry-v2.neardesk-op-7708.testnet"
RPCS = ["https://rpc.testnet.fastnear.com", "https://test.rpc.fastnear.com", "https://archival-rpc.testnet.near.org", "https://rpc.testnet.near.org"]


def chain_view(contract: str, method: str, args: dict):
    """A contract view, over whichever public RPC answers (they throttle: back off and rotate)."""
    import time as _t
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "query", "params": {
        "request_type": "call_function", "finality": "final", "account_id": contract, "method_name": method,
        "args_base64": base64.b64encode(json.dumps(args).encode()).decode()}}).encode()
    last = None
    for attempt in range(6):
        for url in RPCS:
            try:
                req = urllib.request.Request(url, data=body, headers={"content-type": "application/json", "user-agent": "neardesk-e2e/1.0"})
                res = json.load(urllib.request.urlopen(req, timeout=30))
                if "result" in res and "result" in res["result"]:
                    return json.loads(bytes(res["result"]["result"]).decode())
                last = res.get("error")
            except Exception as exc:  # noqa: BLE001
                last = exc
        _t.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"no RPC answered: {last}")


def independent_verify(entry: dict, owner: str) -> dict:
    """A reader that trusts nothing but the contract's data: re-derives every claim."""
    out = {}
    d = json.loads(entry["declaration"])
    out["declaration_v2"] = d.get("kind") == "neardesk.hardware.declaration.v2"
    out["signed_for_this_contract"] = entry["operator_recipient"] == REGISTRY and d.get("operator_recipient") == REGISTRY
    out["indexed_by_the_boards_key"] = entry.get("board_account") == d["board_account"]
    board_raw = b58d(d["board_pubkey"].split(":")[1])
    out["identity_consistent"] = d["board_account"] == board_raw.hex() and d["board_did"] == "did:near:" + board_raw.hex()
    out["board_signed_it"] = entry["station_pubkey"] == d["board_pubkey"] and verify_ed(board_raw, bytes.fromhex(entry["station_signature"]), entry["declaration"].encode())
    op_raw = b58d(entry["operator_pubkey"].split(":")[1])
    out["owner_signed_it"] = verify_ed(op_raw, bytes.fromhex(entry["operator_signature"]), nep413_digest(entry["declaration"], bytes.fromhex(entry["operator_nonce"]), entry["operator_recipient"]))
    out["key_is_owners"] = op_raw.hex() == owner                  # owner is an implicit account: its id is its key
    out["names_owner"] = d["owner"] == owner and entry["owner"] == owner
    return out




def container_call(contract: str, method: str, args: dict) -> dict:
    """Send a contract transaction from the emulator's relayer account (what a relayer can do, an attacker's relayer can too)."""
    import subprocess, os
    code = (
        "import sys, json, asyncio\n"
        "sys.path.insert(0, '/opt/neardesk/api')\n"
        "from app.near_chain.onchain import near_onchain\n"
        "from app.near_chain.contract_ops import call_contract\n"
        "p = json.load(sys.stdin)\n"
        "print(json.dumps(asyncio.run(call_contract(near_onchain, p['contract'], p['method'], p['args']))))\n"
    )
    r = subprocess.run(["docker", "exec", "-i", "neardesk-jetson-nano", "python", "-c", code], input=json.dumps({"contract": contract, "method": method, "args": args}),
                       capture_output=True, text=True, encoding="utf8", env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    out = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        return json.loads(out)
    except ValueError:
        return {"ok": False, "error": (r.stderr or r.stdout)[-300:]}


def declaration_text(decl: dict) -> str:
    return json.dumps(decl, sort_keys=True, separators=(",", ":"))


def forge_registration(board: "Wallet", wallet: "Wallet", owner: str, station: str, board_id: str, issued_at: int, nonce: bytes | None = None, recipient: str | None = None) -> dict:
    """The arguments of a `register` call that is internally perfect (both signatures valid) for ANY owner we name."""
    import os as _os
    nonce = nonce or _os.urandom(32)
    recipient = recipient or REGISTRY
    decl = {"kind": "neardesk.hardware.declaration.v2", "board_id": board_id, "owner": owner, "board_pubkey": board.pub, "board_account": board.account,
            "board_did": "did:near:" + board.account, "station": station, "hardware_type": "fake", "endpoint": "x", "network": "testnet",
            "issued_at": issued_at, "operator_nonce": nonce.hex(), "operator_recipient": recipient}
    text = declaration_text(decl)
    return {"declaration": text, "station_signature": board.priv.sign(text.encode()).hex(), "station_pubkey": board.pub,
            "operator_signature": wallet.priv.sign(nep413_digest(text, nonce, recipient)).hex(), "operator_pubkey": wallet.pub,
            "operator_nonce": nonce.hex(), "operator_recipient": recipient}
