"""
Execute an approved NEAR Intents swap with the BOARD'S OWN wallet.

Each board is its own account: its Ed25519 key (board/keys.py) is a NEAR implicit account, the same one
its DID names. That account is the spending wallet. The operator funds it with what they are willing to
let the board swap, and every swap still needs the operator's approval in the gate. Limits, all enforced here:

  - only an APPROVED, not-yet-executed intent_swap approval can run, and only once;
  - the swap must start on NEAR (a NEAR key can only fund a NEAR token);
  - one swap is capped at SWAP_MAX_USD;
  - the wallet must really hold the token and enough NEAR for gas, or nothing is signed.

The key never leaves the board, and mainnet RPC goes through the same provider fallback as everything else.
"""

import base64
import json
import logging
import time
from typing import Any, Dict, Optional

from app.board.keys import board_key
from app.config import settings
from app.near_chain.contract_ops import _sign_and_broadcast
from app.near_chain.onchain import NearOnChainClient, post_rpc
from app.near_intents.swap import IntentsError, near_intents

logger = logging.getLogger("neardesk.swap_exec")

MIN_GAS_NEAR = 0.02  # a token transfer costs well under this; refuse a wallet that cannot pay it
YOCTO = 10**24


class BoardWallet(NearOnChainClient):
    """The board's key on NEAR mainnet. Same signing code as the testnet client, a different key and network."""

    def __init__(self) -> None:  # noqa: D107 - intentionally does not call the parent (no station key)
        self.rpc_url = settings.NEAR_MAINNET_RPC_URL
        self.network = "mainnet"
        self.priv_key = board_key._load_or_create()
        self.pub_key = self.priv_key.public_key()
        self.account_id = board_key.account_id


_wallet: Optional[BoardWallet] = None


def wallet() -> BoardWallet:
    global _wallet
    if _wallet is None:
        _wallet = BoardWallet()
    return _wallet


async def _query(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    data = await post_rpc(settings.NEAR_MAINNET_RPC_URL, {"jsonrpc": "2.0", "id": "neardesk-wallet", "method": "query", "params": request})
    return (data or {}).get("result")


async def wallet_status(token_contract: Optional[str] = None) -> Dict[str, Any]:
    """The board wallet on mainnet: address, NEAR balance and (optionally) a token balance."""
    w = wallet()
    account = await _query({"request_type": "view_account", "finality": "final", "account_id": w.account_id})
    status: Dict[str, Any] = {
        "account_id": w.account_id,
        "did": board_key.did,
        "network": "mainnet",
        "exists": bool(account and "amount" in account),
        "near_balance": round(int(account["amount"]) / YOCTO, 6) if account and "amount" in account else 0.0,
        "swap_max_usd": settings.SWAP_MAX_USD,
        "explorer_url": f"https://nearblocks.io/address/{w.account_id}",
    }
    if token_contract:
        res = await _query({
            "request_type": "call_function", "finality": "final", "account_id": token_contract, "method_name": "ft_balance_of",
            "args_base64": base64.b64encode(json.dumps({"account_id": w.account_id}).encode()).decode(),
        })
        try:
            status["token_balance_base"] = json.loads(bytes(res["result"]).decode()) if res and "result" in res else "0"
        except Exception:
            status["token_balance_base"] = "0"
    return status


def _refuse(reason: str, code: str) -> Dict[str, Any]:
    return {"status": "not_executed", "ok": False, "code": code, "output": reason, "executed_at": time.time()}


async def execute_approved_swap(req) -> Dict[str, Any]:
    """Run one approved swap. `req` is the ApprovalRequest; the result is also stored in its payload."""
    payload = req.payload
    if req.action_type != "intent_swap" or req.status != "approved":
        return _refuse("Only an approved swap can be executed.", "NOT_APPROVED")
    previous = payload.get("execution_result") or {}
    if previous.get("status") in ("submitted", "executing"):
        return previous  # idempotent: an approval funds one swap, once
    payload["execution_result"] = {"status": "executing", "output": "Signing with the board wallet.", "executed_at": time.time()}

    def finish(result: Dict[str, Any]) -> Dict[str, Any]:
        payload["execution_result"] = result
        return result

    try:
        usd = float((payload.get("quote") or {}).get("amount_in_usd") or 0)
    except (TypeError, ValueError):
        usd = 0.0
    if usd <= 0:
        return finish(_refuse("The quote carries no USD value, so the spending cap cannot be checked. Nothing was signed.", "NO_USD_VALUE"))
    if usd > settings.SWAP_MAX_USD:
        return finish(_refuse(f"This swap is worth about ${usd:.2f}; the board's cap per swap is ${settings.SWAP_MAX_USD:.2f}. Nothing was signed.", "OVER_CAP"))

    try:
        deposit = await near_intents.build_deposit(payload)
    except IntentsError as exc:
        return finish(_refuse(str(exc), "CANNOT_DEPOSIT"))

    tx = deposit["transaction"]
    action = tx["actions"][0]
    status = await wallet_status(tx["receiver_id"])
    if status["near_balance"] < MIN_GAS_NEAR:
        return finish(_refuse(
            f"The board wallet {status['account_id']} holds {status['near_balance']} NEAR on mainnet; it needs at least {MIN_GAS_NEAR} for gas. Fund it, then approve again. Nothing was signed.",
            "WALLET_NEEDS_GAS",
        ))
    try:
        held = int(status.get("token_balance_base") or 0)
    except (TypeError, ValueError):
        held = 0
    if held < int(deposit["amount_in_base"]):
        return finish(_refuse(
            f"The board wallet holds {held} (base units) of {tx['receiver_id']} and the swap needs {deposit['amount_in_base']}. Fund {status['account_id']} with the token, then approve again. Nothing was signed.",
            "WALLET_NEEDS_TOKEN",
        ))

    w = wallet()
    args_bytes = json.dumps(action["args"]).encode()
    actions = w.serialize_function_call_action(action["method"], args_bytes, int(action["gas"]), int(action["deposit"]))
    sent = await _sign_and_broadcast(w, tx["receiver_id"], actions, 1)
    if not sent.get("ok"):
        return finish(_refuse(f"The deposit transaction failed: {sent.get('error')}", "TX_FAILED"))

    result: Dict[str, Any] = {
        "status": "submitted",
        "ok": True,
        "tx_hash": sent["tx_hash"],
        "explorer_url": sent["explorer_url"],
        "deposit_address": deposit["deposit_address"],
        "output": f"Deposit sent from the board wallet. 1Click is delivering to {deposit['recipient']}.",
        "executed_at": time.time(),
    }
    try:
        await near_intents.submit_deposit(sent["tx_hash"], deposit["deposit_address"])
    except IntentsError as exc:
        result["notice"] = f"The deposit is on chain, but 1Click was not notified ({exc}); it will still detect it."
    logger.info("Swap deposit sent: %s", sent["tx_hash"])
    return finish(result)
