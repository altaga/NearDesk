r"""
Deploy the NearDesk hardware registry contract to NEAR testnet.

    .venv\Scripts\python.exe scripts\deploy_registry.py [contract_id]

It creates the contract account if it does not exist yet and uploads the
compiled wasm. The transaction is built, signed and broadcast by the desk
itself (pure Python, no near-cli needed): the station account pays for it.
"""

import asyncio
import base64
import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

API_DIR = Path(__file__).resolve().parents[1]
REPO = API_DIR.parent.parent
sys.path.insert(0, str(API_DIR))

from app.config import settings  # noqa: E402
from app.near_chain.onchain import near_onchain, b58encode  # noqa: E402
from app.near_chain.contract_ops import (  # noqa: E402
    call_contract,
    create_account_and_deploy,
    deploy_contract,
    read_contract,
    serialize_add_key_action,
    _serialize_access_key_permission_full_access,
    _serialize_function_call_permission,
)

WASM_PATH = (
    REPO
    / "contracts"
    / "hardware_registry"
    / "target"
    / "wasm32-unknown-unknown"
    / "release"
    / "hardware_registry.wasm"
)
KEY_FILE = API_DIR / "data" / "registry_key.json"

# The registry lives in a sub account of the station: only the parent account
# can create it, and the station is the one that publishes the registrations.
DEFAULT_CONTRACT_ID = "registry-v2.neardesk-op-7708.testnet"

# The methods the station is allowed to call on the registry.
REGISTRY_METHODS = [
    "register",
    "deactivate",
    "registrations_for",
    "all_registrations",
    "station_of",
    "registration_of",
    "owner_of",
    "registration_count",
]


def load_or_create_key():
    """The key of the contract account (only needed to deploy it)."""
    if KEY_FILE.exists():
        data = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        seed = base64.b64decode(data["private_key_b64"])
    else:
        key = ed25519.Ed25519PrivateKey.generate()
        seed = key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        KEY_FILE.write_text(
            json.dumps(
                {
                    "private_key_b64": base64.b64encode(seed).decode("ascii"),
                    "created_at": data_created_at(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"new contract account key stored in {KEY_FILE}")

    private_key = ed25519.Ed25519PrivateKey.from_private_bytes(seed)
    return private_key, private_key.public_key().public_bytes_raw()


def data_created_at() -> int:
    import time

    return int(time.time())


class RegistryClient:
    """Signs with the contract account's own key (it has full access to itself)."""

    def __init__(self, account_id: str, pub_bytes: bytes):
        private_key, _ = load_or_create_key()
        self.priv_key = private_key
        self.pub_key = private_key.public_key()
        self.account_id = account_id
        self.rpc_url = settings.NEAR_RPC_URL
        self.network = "testnet"

    serialize_string = near_onchain.serialize_string
    serialize_public_key = near_onchain.serialize_public_key
    serialize_transfer_action = near_onchain.serialize_transfer_action
    serialize_function_call_action = near_onchain.serialize_function_call_action
    get_access_key = near_onchain.get_access_key
    get_latest_block_hash = near_onchain.get_latest_block_hash


async def account_exists(account_id: str) -> bool:
    status = await near_onchain.get_account_status(account_id)
    return bool(status.get("exists"))


async def main() -> int:
    contract_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONTRACT_ID

    if not WASM_PATH.exists():
        print(f"The wasm is missing: {WASM_PATH}")
        print("Build it with: powershell -ExecutionPolicy Bypass -File contracts\\build.ps1")
        return 1

    wasm = WASM_PATH.read_bytes()
    print(f"wasm        : {WASM_PATH} ({len(wasm)} bytes)")
    print(f"station     : {near_onchain.account_id}")
    print(f"contract id : {contract_id}")

    private_key, contract_pub = load_or_create_key()
    station_pub = near_onchain.pub_key.public_bytes_raw()
    print(f"contract key: ed25519:{b58encode(contract_pub)}")
    print(f"station key : ed25519:{b58encode(station_pub)}")

    if await account_exists(contract_id):
        print("the account exists: deploying (upgrade)")
        # Only the account itself may deploy code to itself, so the upgrade is
        # signed with the contract account's own key.
        result = await deploy_contract(
            RegistryClient(contract_id, contract_pub), contract_id, wasm
        )
    else:
        print("the account does not exist: creating it and deploying")
        keys = [
            # The station drives the registry, but only on the registry methods.
            (
                station_pub,
                _serialize_function_call_permission(None, contract_id, REGISTRY_METHODS),
            ),
            # The contract keeps its own full access key.
            (contract_pub, _serialize_access_key_permission_full_access()),
        ]
        result = await create_account_and_deploy(
            near_onchain, contract_id, keys, wasm
        )

    print(json.dumps({k: v for k, v in result.items() if k != "receipt"}, indent=2))
    if not result.get("ok"):
        print("DEPLOY FAILED")
        return 1

    # The init method of the contract is called by the deploy action, but that
    # call inherits the gas of the transaction and a deploy-only transaction
    # carries none: the contract would stay without state. We call it
    # explicitly, with gas, right after the deployment.
    view = await read_contract(settings.NEAR_RPC_URL, contract_id, "registration_count")
    if view.get("ok"):
        print("\nthe contract is already initialized")
    else:
        print("\ninitializing the contract...")
        init = await call_contract(
            RegistryClient(contract_id, contract_pub),
            contract_id,
            "new",
            {},
            gas=30_000_000_000_000,
        )
        print("init ok:", init.get("ok"), "|", str(init.get("error"))[:200])
        print("tx:", init.get("explorer_url"))

        view = await read_contract(
            settings.NEAR_RPC_URL, contract_id, "registration_count"
        )
        print("state ready:", view.get("ok"), "registrations:", view.get("json"))
        if not view.get("ok"):
            print("THE CONTRACT DID NOT INITIALIZE")
            return 1

    print(f"\ncontract live at: {contract_id}")
    print(f"tx: {result.get('explorer_url')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
