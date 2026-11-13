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
    board_raw = b58d(d["board_pubkey"].split(":")[1])
    out["identity_consistent"] = d["board_account"] == board_raw.hex() and d["board_did"] == "did:near:" + board_raw.hex()
    out["board_signed_it"] = entry["station_pubkey"] == d["board_pubkey"] and verify_ed(board_raw, bytes.fromhex(entry["station_signature"]), entry["declaration"].encode())
    op_raw = b58d(entry["operator_pubkey"].split(":")[1])
    out["owner_signed_it"] = verify_ed(op_raw, bytes.fromhex(entry["operator_signature"]), nep413_digest(entry["declaration"], bytes.fromhex(entry["operator_nonce"]), entry["operator_recipient"]))
    out["key_is_owners"] = op_raw.hex() == owner                  # owner is an implicit account: its id is its key
    out["names_owner"] = d["owner"] == owner and entry["owner"] == owner
    return out


