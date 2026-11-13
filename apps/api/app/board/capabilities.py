"""
What THIS board can do beyond the basics. The desk reads this and shows only what the board really offers;
it never branches on what kind of machine a board is.
"""

from typing import Any, Dict

from app.near_ai import local as local_llm


async def report() -> Dict[str, Any]:
    st = await local_llm.status()
    tiers = (["local"] if st["available"] else []) + ["light", "smart", "heavy"]
    return {
        "local_model": {"available": st["available"], "name": st["model"]},
        "auto_routing": bool(st["available"]),   # automatic routing uses the local model to place unclear requests
        "tiers": tiers,
    }
