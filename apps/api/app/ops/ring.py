"""
Board-local activity ring: what this board did recently, with real timings.

An in-memory ring (the last 300 events) fed by the places that matter: chat turns (model, tier, tools, tokens,
cost, duration), approvals, jobs, web searches, anchoring. It answers "what has this board been doing, and what
failed?" without any outside service.
"""

import time
from collections import deque
from typing import Any, Deque, Dict, List

_ring: Deque[Dict[str, Any]] = deque(maxlen=300)


def record(kind: str, summary: str, ok: bool = True, ms: float | None = None, **detail: Any) -> None:
    _ring.appendleft({"t": time.time(), "kind": kind, "summary": summary[:200], "ok": ok, "ms": None if ms is None else round(ms), **detail})


def recent(limit: int = 50, kind: str | None = None, only_failures: bool = False) -> List[Dict[str, Any]]:
    rows = [e for e in _ring if (kind is None or e["kind"] == kind) and (not only_failures or not e["ok"])]
    return rows[:limit]
