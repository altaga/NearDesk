"""
End to end test of the registry HTTP endpoints.

The browser asks the station for a proposal, signs the declaration with a
NEP-413 signature and hands it back: the station publishes it on chain.

Run: .venv\\Scripts\\python.exe scripts\\test_registry_http.py
"""

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: E402

from app.auth.near_auth import nep413_digest  # noqa: E402
from app.auth.session import issue_session_token  # noqa: E402
from app.near_chain.onchain import b58encode  # noqa: E402

BASE = os.getenv("DESK_API_URL", "http://127.0.0.1:8000")

OPERATOR_KEY = ed25519.Ed25519PrivateKey.generate()
OPERATOR_PUB = OPERATOR_KEY.public_key().public_bytes_raw()
OPERATOR_ACCOUNT = OPERATOR_PUB.hex()


def call(path: str, token: str, payload: dict | None = None):
    url = f"{BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Authorization", f"Bearer {token}")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def main() -> int:
    token = issue_session_token(
        account_id=OPERATOR_ACCOUNT,
        public_key=f"ed25519:{b58encode(OPERATOR_PUB)}",
        role="operator_owner",
        is_owner=True,
        network="testnet",
    )

    status, proposal = call(
        "/v1/registry/proposal",
        token,
        {
            "board_id": "jetson-orin-http-01",
            "hardware_type": "NVIDIA Jetson Orin Nano",
            "endpoint": "http://192.168.55.1:8000",
        },
    )
    print("proposal status:", status)
    if status != 200:
        print(json.dumps(proposal, indent=2)[:500])
        return 1
    print("message:", proposal["declaration_message"][:160], "...")
    print("station pubkey:", proposal["station_pubkey"])

    digest = nep413_digest(
        proposal["declaration_message"],
        bytes.fromhex(proposal["operator_nonce"]),
        proposal["operator_recipient"],
    )
    signature = OPERATOR_KEY.sign(digest)

    status, published = call(
        "/v1/registry/publish",
        token,
        {
            "declaration": proposal["declaration"],
            "station_signature": proposal["station_signature"],
            "station_pubkey": proposal["station_pubkey"],
            "operator_signature": signature.hex(),
            "operator_pubkey": f"ed25519:{b58encode(OPERATOR_PUB)}",
        },
    )
    print("\npublish status:", status)
    print(json.dumps(published, indent=2)[:500])
    if status != 200:
        return 1

    time.sleep(5)

    # Read it back through the HTTP reader of the chain.
    from app.board import registry_chain
    import asyncio

    read = asyncio.run(registry_chain.read_registry(OPERATOR_ACCOUNT))
    boards = read.get("boards") or []
    print("\nboards on chain:", [b.get("board_id") for b in boards])
    if any(b.get("board_id") == "jetson-orin-http-01" for b in boards):
        print("\nHTTP REGISTRY ROUND TRIP OK")
        return 0
    print("\nHTTP REGISTRY ROUND TRIP FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
