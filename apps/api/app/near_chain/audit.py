"""
Audit trail: what the operator approved, anchored on NEAR.

Each approved action is hashed and the hash is written to the chain inside a real transaction (see
NearOnChainClient.broadcast_onchain_audit_action). An entry is "anchored" only once the chain has accepted
that transaction, and then it carries the real transaction hash and block. If anchoring is impossible (the
account has no funds, the RPC is down) the entry says so and carries no transaction: nothing is invented.
Entries live in memory for this run of the board.
"""

import asyncio
import hashlib
import json
import logging
import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger("neardesk.audit")


class AuditEntry(BaseModel):
    id: str
    action_type: str
    title: str
    operator: str
    payload_hash: str
    status: str = "pending"            # pending | anchored | not_anchored
    tx_hash: Optional[str] = None
    explorer_url: Optional[str] = None
    block_hash: Optional[str] = None
    reason: Optional[str] = None       # why it is not anchored
    timestamp: float = Field(default_factory=time.time)
    verified_on_chain: bool = False


class OnChainAuditTrail:
    def __init__(self) -> None:
        self._entries: List[AuditEntry] = []

    def record_action(self, action_id: str, action_type: str, title: str, operator: str, payload: Dict[str, Any]) -> AuditEntry:
        # The commitment covers what was approved, but never a secret the approval may carry.
        safe = {k: v for k, v in payload.items() if k not in ("old", "new", "execution_result")}
        payload_hash = "0x" + hashlib.sha256(json.dumps(safe, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        entry = AuditEntry(id=action_id, action_type=action_type, title=title, operator=operator, payload_hash=payload_hash)
        self._entries.insert(0, entry)
        try:
            asyncio.get_running_loop().create_task(self._anchor(entry))
        except RuntimeError:
            entry.status, entry.reason = "not_anchored", "No event loop to send the transaction."
        return entry

    async def _anchor(self, entry: AuditEntry) -> None:
        from app.near_chain.onchain import near_onchain

        try:
            res = await near_onchain.broadcast_onchain_audit_action(entry.title, entry.payload_hash)
        except Exception as exc:  # anchoring must never break the approval that triggered it
            res = {"ok": False, "error": str(exc)}
        if res.get("ok"):
            entry.status, entry.verified_on_chain = "anchored", True
            entry.tx_hash, entry.explorer_url, entry.block_hash = res["tx_hash"], res["explorer_url"], res.get("block_hash")
        else:
            entry.status, entry.reason = "not_anchored", str(res.get("error"))
            logger.warning("Audit entry %s not anchored: %s", entry.id, entry.reason)

    def get_entries(self, limit: int = 50) -> List[AuditEntry]:
        return self._entries[:limit]


audit_trail = OnChainAuditTrail()
