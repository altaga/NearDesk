"""
The hardware registry, anchored in a NEAR contract.

The station owns the hardware and the operator owns the account, so a
registration only makes sense when **both** say yes:

- the **station** signs the canonical declaration with its own Ed25519 key
  (a plain signature over the bytes) and sends the transaction, so the chain
  itself proves which station declared the board;
- the **operator** signs the very same bytes with a NEP-413 signature, so
  nobody can attach hardware to an account that did not consent.

The contract verifies both signatures before it stores anything. This module
is the station side of that ceremony: it proposes the declaration, it signs
it, and it publishes the result on chain.

Nothing here is a mock: the bytes are the ones the contract checks.
"""

import base64
import hashlib
import json
import logging
import os
import time
from typing import Any, Dict, Optional

from app.config import settings, NETWORK_DEFAULTS
from app.near_chain.contract_ops import call_contract, read_contract
from app.near_chain.onchain import b58encode, near_onchain
from app.board.keys import board_key

logger = logging.getLogger("neardesk.registry")

# The account that hosts the registry contract.
REGISTRY_CONTRACT_ID = (
    os.getenv("NEARDESK_REGISTRY_CONTRACT")
    or NETWORK_DEFAULTS[settings.NEAR_NETWORK]["registry"]
)

# The kind of declaration this contract understands.
DECLARATION_KIND = "neardesk.hardware.declaration.v2"


def canonical_declaration(declaration: Dict[str, Any]) -> str:
    """
    The exact text both parties sign.

    Sorted keys, no whitespace: the browser, the station and the contract have
    to agree byte for byte or the signatures will not match.
    """
    return json.dumps(declaration, sort_keys=True, separators=(",", ":"))


def build_declaration(
    owner: str,
    board_id: str,
    hardware_type: str,
    endpoint: str,
    operator_nonce: str,
) -> Dict[str, Any]:
    """
    The hardware statement both sides sign.

    The station is not a field the client can choose: the contract compares it
    with the account that sent the transaction, so a declaration that names
    another station is rejected on chain.
    """
    return {
        "kind": DECLARATION_KIND,
        "board_id": board_id,
        "owner": owner,
        # The board's own identity: derived from its own key, unique per board.
        "board_pubkey": board_key.public_b58,
        "board_account": board_key.account_id,
        "board_did": board_key.did,
        # The account that SENDS the transaction (pays the gas). The contract checks it against the
        # sender, so it cannot be chosen; it is not the board's identity.
        "station": near_onchain.account_id,
        "hardware_type": hardware_type,
        "endpoint": endpoint,
        "network": settings.NEAR_NETWORK,
        "issued_at": int(time.time()),
        "operator_nonce": operator_nonce,
        "operator_recipient": REGISTRY_CONTRACT_ID,
    }


def station_sign(message: str) -> Dict[str, str]:
    """
    Sign the canonical declaration with the BOARD's own key.

    (The contract names this party "station"; here it is the board itself: a signature that only
    this board's key can produce, which is what makes the registration the board's own statement.)
    """
    signature = board_key.sign(message.encode("utf-8"))
    return {
        "station_signature": signature.hex(),
        "station_pubkey": board_key.public_b58,
    }


def build_proposal(
    owner: str,
    board_id: str,
    hardware_type: str,
    endpoint: str,
    operator_nonce: str,
) -> Dict[str, Any]:
    """
    Prepare the pairing: the declaration and the station's signature over it.

    The operator still has to sign the same bytes with the wallet. Until then
    the declaration is a proposal, not a registration.
    """
    declaration = build_declaration(
        owner=owner,
        board_id=board_id,
        hardware_type=hardware_type,
        endpoint=endpoint,
        operator_nonce=operator_nonce,
    )
    message = canonical_declaration(declaration)
    signed = station_sign(message)
    return {
        "contract": REGISTRY_CONTRACT_ID,
        "declaration": declaration,
        "declaration_message": message,
        "operator_nonce": operator_nonce,
        "operator_recipient": REGISTRY_CONTRACT_ID,
        **signed,
    }


def verify_operator_signature(
    message: str,
    operator_signature: str,
    operator_pubkey: str,
    operator_nonce: str,
    operator_recipient: str,
) -> bool:
    """
    Check the operator's NEP-413 signature before spending a transaction.

    The contract does the same check on chain; doing it here turns a broken
    signature into an honest error instead of a failed transaction.
    """
    try:
        from app.auth.near_auth import nep413_digest
        from app.near_chain.onchain import b58decode
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.exceptions import InvalidSignature

        digest = nep413_digest(message, bytes.fromhex(operator_nonce), operator_recipient)
        raw = b58decode(operator_pubkey.replace("ed25519:", ""))
        Ed25519PublicKey.from_public_bytes(raw).verify(
            bytes.fromhex(operator_signature), digest
        )
        return True
    except (InvalidSignature, Exception) as exc:
        logger.warning(f"The operator signature did not verify: {exc}")
        return False


async def publish_registration(
    proposal: Dict[str, Any],
    operator_signature: str,
    operator_pubkey: str,
) -> Dict[str, Any]:
    """
    Publish the registration in the contract.

    The station sends the transaction, so the chain proves that the station
    declared this hardware. The contract checks both signatures.
    """
    declaration = proposal.get("declaration") or {}
    message = canonical_declaration(declaration)

    ok = verify_operator_signature(
        message=message,
        operator_signature=operator_signature,
        operator_pubkey=operator_pubkey,
        operator_nonce=declaration.get("operator_nonce", ""),
        operator_recipient=declaration.get("operator_recipient", REGISTRY_CONTRACT_ID),
    )
    if not ok:
        return {
            "ok": False,
            "error": "INVALID_SIGNATURE",
            "detail": "The operator signature does not match the declaration.",
        }

    result = await call_contract(
        near_onchain,
        REGISTRY_CONTRACT_ID,
        "register",
        {
            "declaration": message,
            "station_signature": proposal.get("station_signature", ""),
            "station_pubkey": proposal.get("station_pubkey", ""),
            "operator_signature": operator_signature,
            "operator_pubkey": operator_pubkey,
            "operator_nonce": declaration.get("operator_nonce", ""),
            "operator_recipient": declaration.get("operator_recipient", REGISTRY_CONTRACT_ID),
        },
    )

    if not result.get("ok"):
        return {
            "ok": False,
            "error": "CONTRACT_CALL_FAILED",
            "detail": result.get("error"),
            "tx_hash": result.get("tx_hash", ""),
        }

    return {
        "ok": True,
        "tx_hash": result.get("tx_hash", ""),
        "explorer_url": result.get("explorer_url", ""),
        "board_id": declaration.get("board_id", ""),
        "owner": declaration.get("owner", ""),
    }


async def read_registry(owner: str) -> Dict[str, Any]:
    """The boards this operator owns, according to the chain."""
    view = await read_contract(
        settings.NEAR_RPC_URL, REGISTRY_CONTRACT_ID, "registrations_for", {"owner": owner}
    )
    if not view.get("ok"):
        return {"ok": False, "error": view.get("error"), "boards": []}
    return {"ok": True, "boards": view.get("json") or []}
