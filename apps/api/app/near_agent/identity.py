"""
Agent profile for this board.

Status fields come from the board's own key and pairing state — never a
hardcoded "registered_active" or a fixed Jetson Nano label.
"""

import time
from typing import Any, Dict

from app.board.keys import board_key
from app.board import pairing as pairing_mod
from app.config import settings


class AgentIdentityManager:
    """NEAR Agent profile derived from this board's key and local pairing."""

    agent_name = "Nova"
    version = "0.2.0"

    def get_agent_profile(self) -> Dict[str, Any]:
        account_id = board_key.account_id
        did = board_key.did
        status = pairing_mod.pairing_manager.get_status()
        owner = (status.get("near_owner") or "").strip() or None
        hardware = (status.get("hardware_type") or status.get("board_type") or "").strip() or None
        # On-chain registry verification is a separate endpoint; until the
        # operator publishes, we only know the local pairing claim.
        paired = bool(status.get("paired") or owner)
        registry_status = "paired_local" if paired else "unpaired"

        return {
            "did": did,
            "name": f"{self.agent_name} — NearDesk edge agent",
            "version": self.version,
            "owner": owner,
            "board_account": account_id,
            "hardware_node": hardware,
            "registry_status": registry_status,
            "near_network": settings.NEAR_NETWORK,
            "capabilities": [
                {
                    "name": "NEAR Chain Signatures (MPC)",
                    "chains": ["Bitcoin", "Ethereum", "Solana", "Base", "Arbitrum"],
                    "contract": settings.NEAR_MPC_CONTRACT_ID,
                    "description": "Multi-chain key derivation and native transaction signing without cross-chain bridges",
                },
                {
                    "name": "NEAR Intents (1Click Swaps)",
                    "solver_network": "ChainDefuser",
                    "description": "Cross-chain liquidity routing and execution via autonomous intent solvers",
                },
                {
                    "name": "Hardware custody",
                    "runtime": hardware or "edge board",
                    "description": "Keys, approval gates and the hardware stay on the board; reasoning runs through the cloud AI gateway with optional TEE attestation",
                },
                {
                    "name": "TEE attestation (when the model supports it)",
                    "enclave": "Intel TDX / NVIDIA Confidential Computing",
                    "attestation_endpoint": "/v1/attestation",
                },
            ],
            "security_specs": {
                "fencing": "Scoped FunctionCall Access Keys",
                "approval_gates": "Human-in-the-Loop required for shell and value transfers",
            },
            "last_active": time.time(),
        }


agent_identity = AgentIdentityManager()
