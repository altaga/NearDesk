"""
Board identity: a per-board key, a DID derived from it, and the owner binding verified from the
registry registration alone. Runs under pytest or directly: `python tests/test_board_identity.py`.
"""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cryptography.hazmat.primitives.asymmetric import ed25519

from app.auth.near_auth import nep413_digest
from app.near_agent import did_verify
from app.near_agent.did_verify import verify_registration
from app.near_chain.onchain import b58encode

REGISTRY = "registry-v2.test.testnet"


def _key():
    priv = ed25519.Ed25519PrivateKey.generate()
    raw = priv.public_key().public_bytes_raw()
    return priv, raw, "ed25519:" + b58encode(raw)


def _registration(owner_account=None, tamper=None, board_signer=None, operator_signer=None, active=True):
    """A registration exactly as the contract would hold it."""
    board_priv, board_raw, board_pub = _key()
    owner_priv, owner_raw, owner_pub = _key()
    owner = owner_account or owner_raw.hex()          # default: an implicit account, id == key
    nonce = os.urandom(32)
    declaration = {
        "kind": "neardesk.hardware.declaration.v2", "board_id": "JetsonNano00000001", "owner": owner,
        "board_pubkey": board_pub, "board_account": board_raw.hex(), "board_did": f"did:near:{board_raw.hex()}",
        "station": "relayer.testnet", "hardware_type": "jetson", "endpoint": "x", "network": "testnet",
        "issued_at": 1, "operator_nonce": nonce.hex(), "operator_recipient": REGISTRY,
    }
    if tamper:
        declaration.update(tamper)
    text = json.dumps(declaration, sort_keys=True, separators=(",", ":"))
    (board_signer or board_priv)
    board_sig = (board_signer or board_priv).sign(text.encode())
    op_sig = (operator_signer or owner_priv).sign(nep413_digest(text, nonce, REGISTRY, None))
    entry = {
        "board_id": declaration["board_id"], "owner": owner, "declaration": text,
        "station_signature": board_sig.hex(), "station_pubkey": board_pub,
        "operator_signature": op_sig.hex(), "operator_pubkey": owner_pub,
        "operator_nonce": nonce.hex(), "operator_recipient": REGISTRY, "active": active,
    }
    return entry, owner, owner_pub, board_pub


async def _no_keys(_account):
    return []


def _run(entry, owner, keys=_no_keys, board_pub=None):
    return asyncio.run(verify_registration(entry, owner, keys, board_pub, REGISTRY))


def _failed(result):
    return {c["name"] for c in result["checks"] if not c["ok"]}


def test_valid_registration_is_anchored():
    entry, owner, _, board_pub = _registration()
    r = _run(entry, owner, board_pub=board_pub)
    assert r["anchored"], r
    assert {c["name"] for c in r["checks"]} >= {"board_signature_valid", "owner_signature_valid", "owner_key_belongs_to_owner", "is_this_board"}


def test_declaration_changed_after_signing_is_rejected():
    entry, owner, _, _ = _registration()
    d = json.loads(entry["declaration"]); d["endpoint"] = "evil"
    entry["declaration"] = json.dumps(d, sort_keys=True, separators=(",", ":"))
    assert {"board_signature_valid", "owner_signature_valid"} <= _failed(_run(entry, owner))


def test_signed_by_the_gas_payer_instead_of_the_board_is_rejected():
    other_priv, _, _ = _key()
    entry, owner, _, _ = _registration(board_signer=other_priv)
    assert "board_signature_valid" in _failed(_run(entry, owner))


def test_a_different_wallet_signing_for_the_owner_is_rejected():
    stranger_priv, _, _ = _key()
    entry, owner, _, _ = _registration(operator_signer=stranger_priv)
    assert "owner_signature_valid" in _failed(_run(entry, owner))


def test_owner_key_that_is_not_the_owners_is_rejected():
    entry, owner, _, _ = _registration()
    _, _, impostor_pub = _key()
    entry["operator_pubkey"] = impostor_pub            # someone else's key claims to speak for the owner
    assert {"owner_signature_valid", "owner_key_belongs_to_owner"} & _failed(_run(entry, owner))


def test_registration_for_a_different_owner_is_rejected():
    entry, owner, _, _ = _registration()
    assert "names_this_owner" in _failed(_run(entry, "someone-else.testnet"))


def test_board_identity_must_be_self_consistent():
    entry, owner, _, _ = _registration(tamper={"board_account": "00" * 32})
    assert "board_identity_consistent" in _failed(_run(entry, owner))
    entry, owner, _, _ = _registration(tamper={"board_did": "did:near:" + "11" * 32})
    assert "board_identity_consistent" in _failed(_run(entry, owner))


def test_it_must_be_this_board():
    entry, owner, _, _ = _registration()
    _, _, other_board = _key()
    assert "is_this_board" in _failed(_run(entry, owner, board_pub=other_board))


def test_a_signature_made_for_another_contract_is_rejected():
    entry, owner, _, _ = _registration()
    d = json.loads(entry["declaration"])
    assert _run(entry, owner)["anchored"]
    entry["operator_recipient"] = "elsewhere.testnet"
    assert "signed_for_this_contract" in _failed(_run(entry, owner))


def test_deactivated_registration_is_not_anchored():
    entry, owner, _, _ = _registration(active=False)
    assert "registration_active" in _failed(_run(entry, owner))


def test_named_owner_needs_the_key_on_chain():
    entry, owner, owner_pub, _ = _registration(owner_account="alice.testnet")
    async def has_key(_a): return [owner_pub]
    async def not_key(_a): return ["ed25519:" + b58encode(os.urandom(32))]
    async def unreadable(_a): return None
    assert _run(entry, owner, has_key)["anchored"]
    assert "owner_key_belongs_to_owner" in _failed(_run(entry, owner, not_key))
    assert "owner_key_belongs_to_owner" in _failed(_run(entry, owner, unreadable))


def test_board_key_is_per_board_stable_and_private():
    from app.board import keys
    original = keys.KEY_PATH
    keys.KEY_PATH = Path(tempfile.mkdtemp()) / "board_key.json"
    try:
        a, b = keys.BoardKey(), keys.BoardKey()
        assert a.account_id == b.account_id                       # persists across restarts
        assert len(a.account_id) == 64 and a.did == f"did:near:{a.account_id}"
        assert a.public_b58.startswith("ed25519:") and a.multibase.startswith("z")
        keys.KEY_PATH.unlink()
        assert keys.BoardKey().account_id != a.account_id         # a new board is a new identity
    finally:
        keys.KEY_PATH = original


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print("FAIL", name, "->", repr(exc))
    sys.exit(1 if failed else 0)
