"""
Register (and later deactivate) a probe board for the station account.

The station account is the one the desk logs in as locally, so this is how we
check that the desk unlocks when the registry stops being empty, and locks
again when the board is retired.

Usage:
  .venv\\Scripts\\python.exe scripts\\probe_board.py register
  .venv\\Scripts\\python.exe scripts\\probe_board.py deactivate
"""

import asyncio
import os
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: E402

from app.auth.near_auth import nep413_digest  # noqa: E402
from app.board import registry_chain  # noqa: E402
from app.near_chain.onchain import b58encode, near_onchain  # noqa: E402

BOARD_ID = "probe-unlock-test"


async def register() -> int:
    key = ed25519.Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes_raw()
    owner = near_onchain.account_id

    nonce = os.urandom(32).hex()
    proposal = registry_chain.build_proposal(
        owner=owner,
        board_id=BOARD_ID,
        hardware_type="NVIDIA Jetson Edge Node (probe)",
        endpoint="http://192.168.55.1:8000",
        operator_nonce=nonce,
    )

    digest = nep413_digest(
        proposal["declaration_message"],
        bytes.fromhex(nonce),
        proposal["operator_recipient"],
    )
    signature = key.sign(digest)

    result = await registry_chain.publish_registration(
        proposal=proposal,
        operator_signature=signature.hex(),
        operator_pubkey=f"ed25519:{b58encode(pub)}",
    )
    print("register:", result.get("ok"), result.get("tx_hash") or result.get("detail"))
    return 0 if result.get("ok") else 1


async def deactivate() -> int:
    from app.near_chain.contract_ops import call_contract

    result = await call_contract(
        near_onchain,
        registry_chain.REGISTRY_CONTRACT_ID,
        "deactivate",
        {"board_id": BOARD_ID},
    )
    print("deactivate:", result.get("ok"), result.get("tx_hash") or result.get("error"))
    return 0 if result.get("ok") else 1


async def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else "register"
    if action == "register":
        return await register()
    if action == "deactivate":
        return await deactivate()
    print("usage: probe_board.py [register|deactivate]")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
