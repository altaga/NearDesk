import os
from pathlib import Path
from typing import Dict, Any, List

from app.config import settings

MEMORY_FILE = Path(os.environ.get("DESK_ROOT", Path.cwd())) / ".desk" / "SOVEREIGN_MEMORY.md"

DEFAULT_MEMORY = f"""# NearDesk Sovereign Agent Memory

## System Invariants
- This board is an NVIDIA Jetson Nano (4GB). It holds the keys, the approvals
  and the hardware; the reasoning happens in the NEAR AI cloud, with hardware
  attestation. It runs no local model server.
- Jetson edge node execution runs with deterministic approval gates for destructive commands.
- Foreign blockchain transactions must be signed via NEAR Chain Signatures MPC (`v1.signer`).
- All cloud inference spend strictly capped at ${settings.NEAR_MAX_BUDGET_USD:.2f} USD.
- Operator actions must be hashed and committed to the on-chain audit trail.

## Known Hardware Topology
- Node: NVIDIA Jetson Nano Developer Kit (4GB)
- Inference: NEAR AI Cloud (tiered models via the NearDesk cloud gateway) — cloud only
- Gadget Link: 192.168.55.1:8800
- Protocol: NEAR {settings.NEAR_NETWORK.capitalize()} (`{settings.NEAR_RPC_URL}`)
"""

class MemoryManager:
    def __init__(self):
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        if not MEMORY_FILE.exists():
            MEMORY_FILE.write_text(DEFAULT_MEMORY, encoding="utf-8")

    def get_memory(self) -> Dict[str, Any]:
        try:
            content = MEMORY_FILE.read_text(encoding="utf-8")
            return {"ok": True, "content": content, "path": str(MEMORY_FILE)}
        except Exception as e:
            return {"ok": False, "error": str(e), "content": DEFAULT_MEMORY}

    def save_memory(self, content: str) -> Dict[str, Any]:
        try:
            MEMORY_FILE.write_text(content, encoding="utf-8")
            return {"ok": True, "size": len(content)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

memory_manager = MemoryManager()
