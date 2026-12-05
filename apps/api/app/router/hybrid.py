import logging
from typing import Dict, Any, Tuple
from app.config import settings

logger = logging.getLogger("neardesk.router")

# Keywords fulfilled by local tools / deterministic handlers.
# Includes Spanish aliases so operators can phrase the same intents in ES.
LOCAL_INTENTS = [
    # Hardware & Telemetry
    "metrics", "cpu", "gpu", "ram", "memory", "temperature", "temp", "status", "hardware",
    "metricas", "métricas", "temperatura", "memoria", "rendimiento",
    # Budget & Ledger
    "budget", "spent", "balance", "cost", "tokens", "funds",
    "presupuesto", "saldo", "gastado", "costo", "tokens", "fondos",
    # Chain Signatures (MPC)
    "derive", "address", "mpc", "solana address", "ethereum address", "bitcoin address",
    "deriva", "dirección", "direccion", "wallet", "billetera",
    # NEAR Intents (1Click Swaps)
    "quote", "swap rate", "swap", "defuse", "exchange",
    "cotiza", "cotizacion", "cotización", "cambiar", "intercambio", "tasa",
    # TEE Attestation
    "attestation", "tee", "atestación", "atestacion"
]

class HybridRouter:
    """Intelligently routes requests between local edge handling and NEAR AI Cloud to minimize spend."""
    
    def route_prompt(self, message: str) -> Tuple[str, str]:
        """
        Returns (route_tier, reason).
        Tiers: 'local_fast' | 'near_cloud'
        """
        lower = message.lower()

        # 2. Check LLM_MODE configuration
        if settings.LLM_MODE == "local_only":
            # A board with no local inference target cannot infer locally.
            # It goes to the cloud rather than pretend a local answer exists.
            if not settings.OLLAMA_URL:
                return "near_cloud", "local_only_requested_but_no_local_inference_target"
            return "local_fast", "forced_local_only_mode"
        if settings.LLM_MODE == "near_cloud":
            return "near_cloud", "forced_near_cloud_mode"

        # 3. Explicit Expert Persona requested (@SecurityAuditor, etc.) -> Cloud Reasoning
        if "@" in message:
            return "near_cloud", "expert_persona_reasoning"

        # 4. Quick deterministic heuristic: if query is directly actionable locally, save tokens!
        for kw in LOCAL_INTENTS:
            if kw in lower:
                return "local_fast", f"matched_deterministic_intent_{kw}"

        # 5. Complex reasoning, coding, or open queries -> NEAR AI Cloud
        return "near_cloud", "complex_reasoning_routed_to_near_ai"

hybrid_router = HybridRouter()
