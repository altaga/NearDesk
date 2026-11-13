"""
End to end test of the registry write path.

The station signs the declaration, the operator signs the same bytes with a
NEP-413 signature, the contract verifies both and stores the registration, and
the registry is read back from the chain.

Run: .venv\\Scripts\\python.exe scripts\\test_registry_roundtrip.py
"""

import asyncio
import json
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: E402

from app.auth.near_auth import nep413_digest  # noqa: E402
from app.board import registry_chain  # noqa: E402
from app.near_chain.onchain import b58encode  # noqa: E402

# The operator of this test: a locally generated key, so the test never
# pretends to be somebody else's wallet.
OPERATOR_KEY = ed25519.Ed25519PrivateKey.generate()
OPERATOR_PUB = OPERATOR_KEY.public_key().public_bytes_raw()
OPERATOR_ACCOUNT = OPERATOR_PUB.hex()  # implicit account id


async def main() -> int:
    print(f"operator account: {OPERATOR_ACCOUNT}")

    # 1. The station proposes and signs.
    proposal = registry_chain.build_proposal(
        owner=OPERATOR_ACCOUNT,
        board_id="jetson-orin-test-01",
        hardware_type="NVIDIA Jetson Orin Nano",
        endpoint="http://192.168.55.1:8000",
        operator_nonce="",
    )
    # A fresh nonce, as the browser would get one.
    import os

    nonce = os.urandom(32).hex()
    proposal = registry_chain.build_proposal(
        owner=OPERATOR_ACCOUNT,
        board_id="jetson-orin-test-01",
        hardware_type="NVIDIA Jetson Orin Nano",
        endpoint="http://192.168.55.1:8000",
        operator_nonce=nonce,
    )
    message = proposal["declaration_message"]
    print("\ndeclaration:", message[:200], "...")
    print("station pubkey:", proposal["station_pubkey"])

    # 2. The operator signs the same bytes with NEP-413.
    digest = nep413_digest(
        message,
        bytes.fromhex(nonce),
        proposal["operator_recipient"],
    )
    signature = OPERATOR_KEY.sign(digest)
    operator_pubkey = f"ed25519:{b58encode(OPERATOR_PUB)}"
    print("operator pubkey:", operator_pubkey)

    # 3. The station publishes it on chain.
    print("\npublishing...")
    result = await registry_chain.publish_registration(
        proposal=proposal,
        operator_signature=signature.hex(),
        operator_pubkey=operator_pubkey,
    )
    print(json.dumps({k: v for k, v in result.items() if k != "receipt"}, indent=2))
    if not result.get("ok"):
        print("PUBLISH FAILED")
        return 1

    await asyncio.sleep(4)

    # 4. Read it back from the chain.
    read = await registry_chain.read_registry(OPERATOR_ACCOUNT)
    print("\nread back ok:", read.get("ok"))
    boards = read.get("boards") or []
    print("boards:", json.dumps(boards, indent=2)[:900])

    if not boards:
        print("THE REGISTRATION DID NOT LAND")
        return 1

    board = boards[0]
    checks = {
        "board_id": board.get("board_id") == "jetson-orin-test-01",
        "owner": board.get("owner") == OPERATOR_ACCOUNT,
        "station": board.get("station") == proposal["declaration"]["station"],
        "endpoint": board.get("endpoint") == "http://192.168.55.1:8000",
        "active": board.get("active") is True,
    }
    print("\nchecks:", json.dumps(checks, indent=2))
    if all(checks.values()):
        print("\nREGISTRY ROUND TRIP OK")
        return 0
    print("\nREGISTRY ROUND TRIP FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
