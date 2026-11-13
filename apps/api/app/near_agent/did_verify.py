"""
Does this board really belong to this wallet? Checked from the chain alone.

A board is tied to its owner in the hardware registry contract. A registration is only stored when
two parties signed the same declaration: the board (with its own key) and the owner (with their
wallet, NEP-413). This module re-checks all of it from what the contract returns, so a reader never
has to trust the board that is asking, nor the NearDesk cloud:

  1. the declaration is the one the contract understands and names this owner;
  2. the board's identity is consistent: pubkey -> implicit account id -> did:near:<id>;
  3. the board's own signature covers the declaration;
  4. the owner's wallet signature covers the same declaration (NEP-413);
  5. the key that signed for the owner really is the owner's: it is a FullAccess key of the account
     on chain, or (for an implicit account, whose id IS its key) it is that key;
  6. the registration is active.

`verify_registration` is pure (give it the registration and a way to list an account's keys), so it
is unit-testable; `verify_board` reads the contract and runs it.
"""

import json
from typing import Any, Awaitable, Callable, Dict, List, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.config import settings
from app.near_chain.onchain import b58decode

DECLARATION_KIND = "neardesk.hardware.declaration.v2"

KeyLister = Callable[[str], Awaitable[Optional[List[str]]]]


def _raw_key(near_key: str) -> bytes:
    raw = b58decode(near_key.replace("ed25519:", "").strip())
    if len(raw) != 32:
        raise ValueError("not a 32 byte Ed25519 key")
    return raw


def _verify(pubkey: bytes, signature: bytes, message: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(pubkey).verify(signature, message)
        return True
    except (InvalidSignature, ValueError):
        return False


def _check(checks: List[Dict[str, Any]], name: str, ok: bool, detail: str = "") -> bool:
    checks.append({"name": name, "ok": bool(ok), "detail": detail})
    return bool(ok)


async def verify_registration(
    entry: Dict[str, Any],
    owner: str,
    list_account_keys: KeyLister,
    this_board_pubkey: Optional[str] = None,
    contract_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify one contract registration. `this_board_pubkey`, when given, must be the board's key."""
    from app.auth.near_auth import nep413_digest

    checks: List[Dict[str, Any]] = []
    owner = owner.lower()

    # 1. the declaration
    declaration_text = str(entry.get("declaration") or "")
    try:
        declaration = json.loads(declaration_text)
    except ValueError:
        _check(checks, "declaration_is_valid_json", False)
        return {"anchored": False, "checks": checks}
    _check(checks, "declaration_is_understood", declaration.get("kind") == DECLARATION_KIND, str(declaration.get("kind")))
    _check(
        checks, "names_this_owner",
        str(declaration.get("owner", "")).lower() == owner and str(entry.get("owner", "")).lower() == owner,
        f"declaration.owner={declaration.get('owner')} contract.owner={entry.get('owner')}",
    )

    # 2. the board's identity is self-consistent
    board_pubkey = str(declaration.get("board_pubkey") or "")
    try:
        raw = _raw_key(board_pubkey)
        implicit = raw.hex()
        _check(
            checks, "board_identity_consistent",
            declaration.get("board_account") == implicit and declaration.get("board_did") == f"did:near:{implicit}",
            f"did:near:{implicit[:12]}...",
        )
    except Exception as exc:  # noqa: BLE001
        raw = b""
        _check(checks, "board_identity_consistent", False, f"bad board key: {exc}")
    if this_board_pubkey is not None:
        _check(checks, "is_this_board", board_pubkey == this_board_pubkey, "the registered key is this board's key")

    # 3. the board signed it, with the key it declares (not with whoever pays the gas)
    board_ok = False
    try:
        sig = bytes.fromhex(str(entry.get("station_signature") or ""))
        same_key = str(entry.get("station_pubkey") or "") == board_pubkey
        board_ok = bool(raw) and same_key and _verify(raw, sig, declaration_text.encode("utf-8"))
        _check(checks, "board_signature_valid", board_ok, "signed by the board's own key" if board_ok else "signature or key mismatch")
    except ValueError:
        _check(checks, "board_signature_valid", False, "malformed signature")

    # 4. the owner consented, with a NEP-413 wallet signature over the same bytes
    operator_key = str(entry.get("operator_pubkey") or "")
    op_ok = False
    try:
        digest = nep413_digest(
            declaration_text,
            bytes.fromhex(str(entry.get("operator_nonce") or "")),
            str(entry.get("operator_recipient") or ""),
            None,
        )
        op_ok = _verify(_raw_key(operator_key), bytes.fromhex(str(entry.get("operator_signature") or "")), digest)
    except Exception:  # noqa: BLE001
        op_ok = False
    _check(checks, "owner_signature_valid", op_ok, "NEP-413 signature over the declaration")

    # 5. that wallet key is the owner's
    belongs = False
    detail = ""
    try:
        operator_raw = _raw_key(operator_key)
        if len(owner) == 64 and all(c in "0123456789abcdef" for c in owner):
            belongs = operator_raw.hex() == owner      # an implicit account IS its key
            detail = "implicit account: the account id is the key" if belongs else "key does not match the implicit account id"
        else:
            keys = await list_account_keys(owner)
            if keys is None:
                detail = "the chain could not be read"
            else:
                belongs = operator_key in keys
                detail = "FullAccess key of the account on chain" if belongs else "not a FullAccess key of that account"
    except Exception as exc:  # noqa: BLE001
        detail = f"error: {exc}"
    _check(checks, "owner_key_belongs_to_owner", belongs, detail)

    # 6. the owner's signature was made for THIS contract (it cannot be lifted from another)
    if contract_id is not None:
        _check(checks, "signed_for_this_contract", entry.get("operator_recipient") == contract_id and declaration.get("operator_recipient") == contract_id, str(entry.get("operator_recipient")))

    # 7. still in force
    _check(checks, "registration_active", entry.get("active", True) is not False)

    return {"anchored": all(c["ok"] for c in checks), "checks": checks}


async def verify_board(
    owner: str,
    board_account: str,
    this_board_pubkey: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Read the registry contract and verify the registration of a board for `owner`.

    The board is found by its ACCOUNT (the hex of its own key), never by its serial: the serial is a
    label that anybody can reuse.
    """
    from app.auth.near_auth import near_auth_manager
    from app.board.registry_chain import REGISTRY_CONTRACT_ID
    from app.near_chain.contract_ops import read_contract

    if not owner:
        return {"anchored": False, "reason": "no_owner", "checks": [], "detail": "This board has no owner yet."}

    view = await read_contract(settings.NEAR_RPC_URL, REGISTRY_CONTRACT_ID, "registrations_for", {"owner": owner})
    if not view.get("ok"):
        return {"anchored": False, "reason": "chain_unreadable", "checks": [], "detail": str(view.get("error"))[:200]}

    entries = [e for e in (view.get("json") or []) if e.get("board_account") == board_account]
    if not entries:
        return {
            "anchored": False, "reason": "not_registered", "checks": [],
            "detail": f"{owner} has no registration for this board in {REGISTRY_CONTRACT_ID}.",
            "contract": REGISTRY_CONTRACT_ID,
        }

    async def keys(account: str) -> Optional[List[str]]:
        return await near_auth_manager._fetch_onchain_access_keys(account, settings.NEAR_RPC_URL)

    result = await verify_registration(entries[-1], owner, keys, this_board_pubkey, REGISTRY_CONTRACT_ID)
    result.update({
        "contract": REGISTRY_CONTRACT_ID,
        "board_id": entries[-1].get("board_id"),
        "board_account": board_account,
        "owner": owner,
        "registered_at_block": entries[-1].get("registered_at"),
        "reason": "ok" if result["anchored"] else "verification_failed",
    })
    return result
