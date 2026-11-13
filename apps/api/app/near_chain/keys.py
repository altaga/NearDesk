"""
Access keys of the accounts this board uses, read from the chain.

A NEAR account's power is its access keys: a FullAccess key can move every token and delete the account,
a FunctionCall key can only call named methods of one contract with a capped gas allowance. This reports
what is really on chain for each account, so the operator sees what could happen, not what we hope.
"""

import time
from typing import Any, Dict, List

from app.board.keys import board_key
from app.config import settings
from app.near_chain.onchain import near_onchain, post_rpc

YOCTO = 10**24


async def _access_keys(account_id: str) -> Dict[str, Any]:
    data = await post_rpc(settings.NEAR_RPC_URL, {
        "jsonrpc": "2.0", "id": "neardesk-keys", "method": "query",
        "params": {"request_type": "view_access_key_list", "finality": "final", "account_id": account_id},
    })
    if data is None:
        return {"account_id": account_id, "reachable": False, "exists": None, "keys": []}
    result = data.get("result") or {}
    if "keys" not in result:
        return {"account_id": account_id, "reachable": True, "exists": False, "keys": []}
    keys: List[Dict[str, Any]] = []
    for k in result["keys"]:
        perm = k.get("access_key", {}).get("permission")
        if perm == "FullAccess":
            keys.append({"public_key": k["public_key"], "kind": "full_access"})
        elif isinstance(perm, dict) and "FunctionCall" in perm:
            fc = perm["FunctionCall"]
            allowance = fc.get("allowance")
            keys.append({
                "public_key": k["public_key"], "kind": "function_call", "receiver_id": fc.get("receiver_id"),
                "method_names": fc.get("method_names") or [],
                "allowance_near": round(int(allowance) / YOCTO, 4) if allowance is not None else None,
            })
    return {"account_id": account_id, "reachable": True, "exists": True, "keys": keys}


async def key_report() -> Dict[str, Any]:
    """The access keys of the board's own account and of the relayer ("station") account that pays for anchoring."""
    accounts = []
    for role, account in (("board wallet", board_key.account_id), ("relayer (pays gas for anchoring and registration)", near_onchain.account_id)):
        info = await _access_keys(account)
        info["role"] = role
        info["full_access_keys"] = sum(1 for k in info["keys"] if k["kind"] == "full_access")
        accounts.append(info)
    return {"network": settings.NEAR_NETWORK, "accounts": accounts, "checked_at": time.time()}
