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

# Tokens the wallet card reports (symbol, contract, decimals).
WATCHED_TOKENS = [
    ("wNEAR", "wrap.near", 24),
    ("USDC", "17208628f84f5d6ad33f0da3bbbeb27ffcb398eac501a31bd6ad2011e36133a1", 6),
    ("USDT", "usdt.tether-token.near", 6),
]

MIN_GAS_NEAR = 0.02  # a token transfer costs well under this; refuse a wallet that cannot pay it
YOCTO = 10**24


class BoardWallet(NearOnChainClient):
    """The board's key on NEAR mainnet. Same signing code as the testnet client, a different key and network."""

    def __init__(self, network: str = "mainnet") -> None:  # noqa: D107 - intentionally does not call the parent (no station key)
        self.rpc_url = settings.NEAR_MAINNET_RPC_URL if network == "mainnet" else settings.NEAR_RPC_URL
        self.network = network
        self.priv_key = board_key._load_or_create()
        self.pub_key = self.priv_key.public_key()
        self.account_id = board_key.account_id


_wallet: Optional[BoardWallet] = None


def wallet() -> BoardWallet:
    global _wallet
    if _wallet is None:
        _wallet = BoardWallet()
    return _wallet


async def _query(request: Dict[str, Any], rpc_url: Optional[str] = None) -> Optional[Dict[str, Any]]:
    data = await post_rpc(rpc_url or settings.NEAR_MAINNET_RPC_URL, {"jsonrpc": "2.0", "id": "neardesk-wallet", "method": "query", "params": request})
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
    # What the board holds besides NEAR: the tokens a swap can start from (and what comes back).
    held = []
    for symbol, contract, decimals in WATCHED_TOKENS:
        raw = await _view_json(w, contract, "ft_balance_of", {"account_id": w.account_id}) if status["exists"] else None
        if raw and int(raw) > 0:
            held.append({"symbol": symbol, "contract": contract, "balance": round(int(raw) / 10**decimals, 6)})
    status["tokens"] = held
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


async def _view_json(w: "BoardWallet", contract: str, method: str, args: Dict[str, Any]) -> Any:
    res = await _query({"request_type": "call_function", "finality": "final", "account_id": contract, "method_name": method,
                        "args_base64": base64.b64encode(json.dumps(args).encode()).decode()}, w.rpc_url)
    try:
        return json.loads(bytes(res["result"]).decode()) if res and "result" in res else None
    except Exception:
        return None


async def storage_needed(w: "BoardWallet", token: str, receiver: str) -> int:
    """yoctoNEAR the board must add so `receiver` can hold `token`: 0 when it is already registered with the token contract."""
    if await _view_json(w, token, "storage_balance_of", {"account_id": receiver}):
        return 0
    bounds = await _view_json(w, token, "storage_balance_bounds", {}) or {}
    return int(bounds.get("min") or 1_250_000_000_000_000_000_000)


async def send_token_deposit(w: "BoardWallet", token: str, receiver: str, amount_base: str, memo: str = "NearDesk 1Click swap", wrap_yocto: int = 0) -> Dict[str, Any]:
    """
    One transaction that moves `amount_base` of `token` to `receiver`, registering the receiver with the token
    first when it is not (an unregistered receiver makes ft_transfer fail AFTER burning gas: the 1Click deposit
    addresses are fresh accounts, so this matters).

    `wrap_yocto` > 0 (only for wrap.near): the board turns that much of its own NEAR into wNEAR in the SAME transaction,
    first. Every action goes to the same contract, so the whole thing is atomic: if the transfer fails, the wrap is undone.
    """
    if wrap_yocto and token != "wrap.near":
        return {"ok": False, "error": "Only NEAR can be wrapped on the fly."}
    need = await storage_needed(w, token, receiver)
    need_self = await storage_needed(w, token, w.account_id) if wrap_yocto else 0
    actions = b""
    count = 0
    if need_self:
        actions += w.serialize_function_call_action("storage_deposit", json.dumps({"account_id": w.account_id, "registration_only": True}).encode(), 30_000_000_000_000, need_self)
        count += 1
    if need:
        actions += w.serialize_function_call_action("storage_deposit", json.dumps({"account_id": receiver, "registration_only": True}).encode(), 30_000_000_000_000, need)
        count += 1
    if wrap_yocto:
        actions += w.serialize_function_call_action("near_deposit", b"{}", 30_000_000_000_000, wrap_yocto)
        count += 1
    actions += w.serialize_function_call_action("ft_transfer", json.dumps({"receiver_id": receiver, "amount": amount_base, "memo": memo}).encode(), 30_000_000_000_000, 1)
    count += 1
    sent = await _sign_and_broadcast(w, token, actions, count)
    sent["registered_receiver"] = bool(need)
    sent["wrapped_near"] = round(wrap_yocto / YOCTO, 6) if wrap_yocto else 0
    return sent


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

    # Keep what 1Click said (where the deposit goes, until when) even if a later check stops the swap: the desk
    # tracks the swap from this address.
    payload["deposit"] = {k: deposit.get(k) for k in ("deposit_address", "deadline", "amount_in", "expected_out", "min_amount_out", "recipient")}
    tx = deposit["transaction"]
    w = wallet()
    extra = await storage_needed(w, tx["receiver_id"], deposit["deposit_address"]) / YOCTO
    status = await wallet_status(tx["receiver_id"])
    try:
        held = int(status.get("token_balance_base") or 0)
    except (TypeError, ValueError):
        held = 0
    need_base = int(deposit["amount_in_base"])
    # NEAR is the swap's source: when the board holds too little wNEAR, it wraps the missing part of its own NEAR inside the
    # same transaction (nothing to do by hand, and it is all-or-nothing).
    wrap_yocto = need_base - held if (held < need_base and tx["receiver_id"] == "wrap.near") else 0
    extra_self = (await storage_needed(w, tx["receiver_id"], w.account_id) / YOCTO) if wrap_yocto else 0
    needed_near = MIN_GAS_NEAR + extra + extra_self + wrap_yocto / YOCTO
    if status["near_balance"] < needed_near:
        why = " (gas, registering the deposit address" + (", and the NEAR to wrap" if wrap_yocto else "") + ")"
        return finish(_refuse(
            f"The board wallet {status['account_id']} holds {status['near_balance']} NEAR on mainnet; this swap needs about {round(needed_near, 5)}{why}. Fund it, then approve again. Nothing was signed.",
            "WALLET_NEEDS_GAS",
        ))
    if held < need_base and not wrap_yocto:
        return finish(_refuse(
            f"The board wallet holds {held} (base units) of {tx['receiver_id']} and the swap needs {deposit['amount_in_base']}. Fund {status['account_id']} with the token, then approve again. Nothing was signed.",
            "WALLET_NEEDS_TOKEN",
        ))

    sent = await send_token_deposit(w, tx["receiver_id"], deposit["deposit_address"], deposit["amount_in_base"], wrap_yocto=wrap_yocto)
    if not sent.get("ok"):
        return finish(_refuse(f"The deposit transaction failed: {sent.get('error')}", "TX_FAILED"))

    result: Dict[str, Any] = {
        "status": "submitted",
        "ok": True,
        "tx_hash": sent["tx_hash"],
        "explorer_url": sent["explorer_url"],
        "deposit_address": deposit["deposit_address"],
        "wrapped_near": sent.get("wrapped_near", 0),
        "output": f"Deposit sent from the board wallet" + (f" (wrapped {sent.get('wrapped_near')} NEAR into wNEAR in the same transaction)" if sent.get("wrapped_near") else "") + f". 1Click is delivering to {deposit['recipient']}.",
        "executed_at": time.time(),
    }
    try:
        await near_intents.submit_deposit(sent["tx_hash"], deposit["deposit_address"])
    except IntentsError as exc:
        result["notice"] = f"The deposit is on chain, but 1Click was not notified ({exc}); it will still detect it."
    logger.info("Swap deposit sent: %s", sent["tx_hash"])
    return finish(result)
