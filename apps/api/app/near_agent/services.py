"""
Paid services this board sells to other agents.

A peer agent pays in NEAR and the board does the work. Nothing is taken on faith: a payment counts only when
the transaction is found on chain, succeeded, and really transferred at least the fee from the peer's account
to this board's account. Each transaction pays for one job, once (receipts are kept on disk, so a replay
after a restart is refused too). Earnings are the sum of verified payments; the board starts at zero.
The services are real: they return what the board really computes (a derived address, a live quote, a file hash).
"""

import hashlib
import json
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.board.keys import board_key
from app.config import settings

logger = logging.getLogger("neardesk.economy")

YOCTO = 10**24
STORE = settings.DATA_DIR / "economy.json"

CATALOG = {
    "mpc_address_derivation": {"name": "MPC Multi-Chain Address Derivation", "fee_near": 0.05, "params": "chain (ethereum|bitcoin|solana|base), path"},
    "intent_solver_quote": {"name": "NEAR Intents Swap Quote", "fee_near": 0.05, "params": "asset_in, asset_out, amount_in"},
    "file_verification": {"name": "Workspace File Verification (sha256)", "fee_near": 0.10, "params": "path"},
}


class PaidTaskReceipt(BaseModel):
    task_id: str = Field(default_factory=lambda: f"task-{uuid.uuid4().hex[:8]}")
    client_agent: str
    service_type: str
    payment_near: float
    payment_tx_hash: str
    output_result: Dict[str, Any]
    timestamp: float = Field(default_factory=time.time)
    status: str = "completed"


class PaymentError(Exception):
    pass


class AgentEconomyService:
    def __init__(self) -> None:
        self._tasks: List[PaidTaskReceipt] = []
        self._load()

    # ------------------------------------------------------------ persistence
    def _load(self) -> None:
        try:
            self._tasks = [PaidTaskReceipt(**t) for t in json.loads(STORE.read_text(encoding="utf-8"))]
        except (OSError, ValueError):
            self._tasks = []

    def _save(self) -> None:
        try:
            STORE.write_text(json.dumps([t.model_dump() for t in self._tasks[:500]]), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------ metrics
    def get_economy_metrics(self) -> Dict[str, Any]:
        return {
            "receiving_account": board_key.account_id,
            "network": settings.NEAR_NETWORK,
            "total_earned_near": round(sum(t.payment_near for t in self._tasks), 4),
            "total_tasks_fulfilled": len(self._tasks),
            "active_services": [{"name": v["name"], "key": k, "fee_near": v["fee_near"], "params": v["params"]} for k, v in CATALOG.items()],
            "recent_tasks": [t.model_dump() for t in self._tasks[:10]],
        }

    # ------------------------------------------------------------ payment
    async def verify_payment(self, tx_hash: str, sender: str, min_near: float) -> float:
        """The NEAR really transferred from `sender` to this board in `tx_hash`. Raises PaymentError otherwise."""
        from app.near_chain.onchain import post_rpc
        from app.near_chain.addresses import b58decode

        try:
            if len(b58decode(tx_hash)) != 32:
                raise ValueError
        except (ValueError, IndexError):
            raise PaymentError("That is not a NEAR transaction hash.")
        data = await post_rpc(settings.NEAR_RPC_URL, {"jsonrpc": "2.0", "id": "neardesk-pay", "method": "tx", "params": [tx_hash, sender]})
        if data is None:
            raise PaymentError("The chain could not be reached to check the payment. Try again.")
        if data.get("error") or "result" not in data:
            raise PaymentError("No such transaction from that account on this network.")
        result = data["result"]
        tx = result.get("transaction") or {}
        if tx.get("signer_id") != sender:
            raise PaymentError("The transaction was not signed by the paying account.")
        if tx.get("receiver_id") != board_key.account_id:
            raise PaymentError(f"The payment must go to this board's account ({board_key.account_id}).")
        status = result.get("status")
        if not (isinstance(status, dict) and "SuccessValue" in status):
            raise PaymentError("The transaction did not succeed.")
        paid = sum(int(a["Transfer"]["deposit"]) for a in tx.get("actions", []) if isinstance(a, dict) and "Transfer" in a)
        if paid / YOCTO + 1e-12 < min_near:
            raise PaymentError(f"Paid {paid / YOCTO:.4f} NEAR; this service costs {min_near}.")
        return paid / YOCTO

    # ------------------------------------------------------------ the work
    async def _perform(self, service_type: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if service_type == "mpc_address_derivation":
            from app.near_chain.mpc import chain_signatures

            res = await chain_signatures.derive_address(str(params.get("chain", "ethereum")), str(params.get("path", "1")))
            if res.get("error"):
                raise PaymentError(f"The service failed ({res['error']}); the payment was not consumed, retry.")
            return res
        if service_type == "intent_solver_quote":
            from app.near_intents.swap import IntentsError, near_intents

            try:
                return await near_intents.get_quote(str(params.get("asset_in", "")), str(params.get("asset_out", "")), str(params.get("amount_in", "")))
            except IntentsError as exc:
                raise PaymentError(f"The service failed ({exc}); the payment was not consumed, retry.")
        if service_type == "file_verification":
            from app.edge.files import resolve_path, PathEscapeError

            try:
                target = resolve_path(str(params.get("path", "")))
            except PathEscapeError:
                raise PaymentError("Path escapes the workspace; the payment was not consumed.")
            if not target.is_file():
                raise PaymentError("No such file in the workspace; the payment was not consumed.")
            return {"path": str(params.get("path")), "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "size": target.stat().st_size}
        raise PaymentError(f"Unknown service. Offered: {', '.join(CATALOG)}")

    async def submit_task(self, client_agent: str, service_type: str, payment_tx_hash: str, params: Dict[str, Any]) -> PaidTaskReceipt:
        if service_type not in CATALOG:
            raise PaymentError(f"Unknown service. Offered: {', '.join(CATALOG)}")
        if any(t.payment_tx_hash == payment_tx_hash for t in self._tasks):
            raise PaymentError("This payment already bought a job.")
        paid = await self.verify_payment(payment_tx_hash, client_agent, CATALOG[service_type]["fee_near"])
        output = await self._perform(service_type, params)
        receipt = PaidTaskReceipt(client_agent=client_agent, service_type=service_type, payment_near=round(paid, 6), payment_tx_hash=payment_tx_hash, output_result=output)
        self._tasks.insert(0, receipt)
        self._save()
        return receipt


agent_economy = AgentEconomyService()
