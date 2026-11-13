"""
Delete the throwaway accounts created while debugging the deploy path.

`probe`, `t1`, `t2` and `t3` were sub accounts of the station used to isolate
which transaction action was failing. The ones that got an access key can be
deleted (the balance goes back to the station); `probe` has no key, so nobody
can delete it: it stays as a dead, empty account.

Run: .venv\\Scripts\\python.exe scripts\\cleanup_test_accounts.py
"""

import asyncio
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from app.near_chain.contract_ops import _sign_and_broadcast  # noqa: E402
from app.near_chain.onchain import near_onchain  # noqa: E402

ACTION_DELETE_ACCOUNT = 7
ACCOUNTS = [
    "t1.neardesk-op-7708.testnet",
    "t2.neardesk-op-7708.testnet",
    "t3.neardesk-op-7708.testnet",
    "probe.neardesk-op-7708.testnet",
]


async def main() -> int:
    for account in ACCOUNTS:
        status = await near_onchain.get_account_status(account)
        if not status.get("exists"):
            print(f"{account}: does not exist, nothing to do")
            continue
        if not status.get("storage_used_bytes") or status.get("balance_yocto") == "0":
            # No keys were ever added: nobody can sign the deletion.
            print(f"{account}: exists but has no key (cannot be deleted), skipped")
            continue

        action = bytes([ACTION_DELETE_ACCOUNT]) + near_onchain.serialize_string(
            near_onchain.account_id
        )
        result = await _sign_and_broadcast(near_onchain, account, action, 1)
        print(f"{account}: deleted={result.get('ok')} {str(result.get('error'))[:120]}")
        await asyncio.sleep(2)

    final = await near_onchain.get_account_status(near_onchain.account_id)
    print("\nstation balance:", final.get("balance_near"), "NEAR")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
