r"""
Deploy the NearDesk hardware registry to NEAR MAINNET, on the account whose key is in secrets.env
(MAINNET_REGISTRY_*), initialize it, and give the boards their restricted key.

    python scripts/deploy_registry_mainnet.py            # dry run: prints what it would do, sends nothing
    python scripts/deploy_registry_mainnet.py --send     # real transactions (they cost real NEAR)

Secrets are read from the repo's gitignored secrets.env and are never printed.
The contract account is also the relayer: it pays the gas of registrations and audit anchoring.
The boards get a FunctionCall key on that account: only the registry methods, only on the registry, with a
gas allowance, so a stolen board key cannot do anything else and cannot spend more than the allowance.
"""

import asyncio
import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ed25519

API_DIR = Path(__file__).resolve().parents[1]
REPO = API_DIR.parent.parent
sys.path.insert(0, str(API_DIR))

from app.near_chain.addresses import b58decode, b58encode  # noqa: E402
from app.near_chain.contract_ops import (  # noqa: E402
    _serialize_function_call_permission,
    _sign_and_broadcast,
    call_contract,
    deploy_contract,
    read_contract,
    serialize_add_key_action,
    storage_cost_for_code,
)
from app.near_chain.onchain import NearOnChainClient, post_rpc  # noqa: E402

RPC = "https://rpc.mainnet.fastnear.com"
YOCTO = 10**24
WASM = REPO / "contracts" / "hardware_registry" / "target" / "wasm32-unknown-unknown" / "release" / "hardware_registry.wasm"
BOARD_KEY_ALLOWANCE = int(0.3 * YOCTO)  # total gas the boards' key may ever spend
METHODS = ["register", "deactivate", "registrations_for", "all_registrations", "station_of", "registration_of", "owner_of", "registration_count"]


def secrets() -> dict:
    out = {}
    for line in (REPO / "secrets.env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


class MainnetKeyClient(NearOnChainClient):
    """Signs as the registry account with its own key, on mainnet."""

    def __init__(self, account_id: str, secret: str) -> None:  # noqa: D107 - skips the parent on purpose
        raw = b58decode(secret.split(":", 1)[1])
        self.priv_key = ed25519.Ed25519PrivateKey.from_private_bytes(raw[:32])
        self.pub_key = self.priv_key.public_key()
        self.account_id = account_id
        self.rpc_url = RPC
        self.network = "mainnet"


async def balance(account: str) -> float:
    data = await post_rpc(RPC, {"jsonrpc": "2.0", "id": 1, "method": "query", "params": {"request_type": "view_account", "finality": "final", "account_id": account}})
    r = (data or {}).get("result") or {}
    return int(r["amount"]) / YOCTO if "amount" in r else 0.0


async def has_code(account: str) -> bool:
    data = await post_rpc(RPC, {"jsonrpc": "2.0", "id": 1, "method": "query", "params": {"request_type": "view_account", "finality": "final", "account_id": account}})
    return ((data or {}).get("result") or {}).get("code_hash", "11111111111111111111111111111111") != "11111111111111111111111111111111"


async def with_retries(label: str, make):
    """A transaction sent right after another can see a stale nonce (the node reads a finalized block): wait and retry."""
    res = {}
    for attempt in range(6):
        res = await make()
        if res.get("ok") or "InvalidNonce" not in str(res.get("error")):
            return res
        print(f"   {label}: nonce not settled yet, waiting 8 s (attempt {attempt + 1}/6)")
        await asyncio.sleep(8)
    return res


async def keys_of(account: str) -> list:
    data = await post_rpc(RPC, {"jsonrpc": "2.0", "id": 1, "method": "query", "params": {"request_type": "view_access_key_list", "finality": "final", "account_id": account}})
    return [(k["public_key"], "FullAccess" if k["access_key"]["permission"] == "FullAccess" else "FunctionCall") for k in ((data or {}).get("result") or {}).get("keys", [])]


async def main() -> int:
    send = "--send" in sys.argv
    s = secrets()
    account = s["MAINNET_REGISTRY_ACCOUNT_ID"]
    board_pub = s["MAINNET_BOARD_RELAY_PUBLIC_KEY"]
    client = MainnetKeyClient(account, s["MAINNET_REGISTRY_PRIVATE_KEY"])
    wasm = WASM.read_bytes()
    need = storage_cost_for_code(len(wasm)) / YOCTO
    bal = await balance(account)
    print(f"account       : {account}")
    print(f"balance       : {bal:.4f} NEAR (the code needs {need:.3f} NEAR locked as storage)")
    print(f"wasm          : {len(wasm)} bytes")
    print(f"boards' key   : {board_pub} -> FunctionCall on {account[:8]}…, allowance {BOARD_KEY_ALLOWANCE / YOCTO} NEAR, methods {METHODS}")
    if bal < need + 0.15:
        print("NOT ENOUGH BALANCE to deploy safely. Nothing was sent.")
        return 1
    if not send:
        print("\ndry run only. Re-run with --send to deploy.")
        return 0

    already = await read_contract(RPC, account, "registration_count")
    if already.get("ok"):
        print("the contract is already deployed and initialized: skipping deploy and init")
    else:
        if await has_code(account):
            print("\n1/3 the code is already on the account: skipping the deploy")
        else:
            print("\n1/3 deploying the contract...")
            res = await with_retries("deploy", lambda: deploy_contract(client, account, wasm))
            print("   ok:", res.get("ok"), "|", str(res.get("error"))[:200], "|", res.get("explorer_url"))
            if not res.get("ok"):
                return 1
            await asyncio.sleep(10)
        print("2/3 initializing it...")
        init = await with_retries("init", lambda: call_contract(client, account, "new", {}, gas=30_000_000_000_000))
        print("   ok:", init.get("ok"), "|", str(init.get("error"))[:200], "|", init.get("explorer_url"))
        state = await read_contract(RPC, account, "registration_count")
        print("   state ready:", state.get("ok"), "registrations:", state.get("json"))
        if not state.get("ok"):
            print("THE CONTRACT DID NOT INITIALIZE")
            return 1

    current = [k for k, _ in await keys_of(account)]
    if board_pub in current:
        print("3/3 the boards' key is already on the account")
    else:
        print("3/3 adding the boards' restricted key...")
        pub = b58decode(board_pub.split(":", 1)[1])
        action = serialize_add_key_action(pub, _serialize_function_call_permission(BOARD_KEY_ALLOWANCE, account, METHODS))
        res = await with_retries("add key", lambda: _sign_and_broadcast(client, account, action, 1))
        print("   ok:", res.get("ok"), "|", str(res.get("error"))[:200], "|", res.get("explorer_url"))
        if not res.get("ok"):
            return 1

    print("\nfinal state")
    print("  balance :", f"{await balance(account):.4f} NEAR")
    for k, kind in await keys_of(account):
        print("  key     :", k, kind)
    print("  contract:", (await read_contract(RPC, account, "registration_count")))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
