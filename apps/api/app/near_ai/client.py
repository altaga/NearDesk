import httpx
import logging
from typing import List, Dict, Any
from app.config import settings

logger = logging.getLogger("neardesk.near_ai")


class NearAIClient:
    """
    Public NEAR AI Cloud reads only (model list, TEE attestation).

    Inference does not go through here: it goes through the NearDesk cloud
    gateway (see cloud.py), which is the only holder of the NEAR AI key. This
    board has no key and sends no credentials to NEAR AI.
    """

    def __init__(self):
        self.base_url = settings.NEARAI_BASE_URL.rstrip("/")

    async def get_models(self) -> List[Dict[str, Any]]:
        """Fetch the public model catalog from NEAR AI Cloud."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"{self.base_url}/models")
                if res.status_code == 200:
                    return res.json().get("data", [])
                logger.warning(f"Failed to fetch NEAR AI models: {res.status_code}")
        except Exception as e:
            logger.error(f"Error connecting to NEAR AI Cloud models: {e}")
        return []


near_ai_client = NearAIClient()
