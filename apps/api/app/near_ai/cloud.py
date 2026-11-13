"""
Client for the NearDesk cloud gateway.

AI tokens and credits are handled by the cloud (the `apps/cloud` Worker), never
by a device. This board holds no NEAR AI key and keeps no ledger: it forwards
the operator's signed session to the gateway, which picks the model for the
tier, charges the account and the desk ceiling, and returns the completion.
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings

logger = logging.getLogger("neardesk.cloud")

# Refusals that must reach the operator as such, not be papered over with a
# local answer: the cloud decided, and the operator needs to know why.
REFUSAL_CODES = {
    "NO_ACCOUNT_BUDGET",
    "ACCOUNT_BUDGET_EXHAUSTED",
    "DESK_BUDGET_EXHAUSTED",
    "rate_limited",
    "missing_session",
    "invalid_session",
}


class CloudGateway:
    @property
    def base_url(self) -> str:
        return (settings.DESK_CLOUD_URL or "").rstrip("/")

    @staticmethod
    def _headers(token: Optional[str]) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @staticmethod
    def _error(res: httpx.Response) -> Dict[str, Any]:
        try:
            body = res.json()
        except Exception:
            body = {}
        err = body.get("error") if isinstance(body.get("error"), dict) else {}
        message = err.get("message") or body.get("detail") or f"Cloud gateway returned HTTP {res.status_code}"
        return {"ok": False, "error": {"code": err.get("code") or f"CLOUD_HTTP_{res.status_code}", "message": str(message)}}

    async def chat(
        self,
        token: Optional[str],
        tier: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Ask the cloud for a completion. Returns {"ok": True, "result", "metering", "account_budget", ...}."""
        if not self.base_url:
            return {
                "ok": False,
                "error": {"code": "CLOUD_NOT_CONFIGURED", "message": "DESK_CLOUD_URL is not configured: this board has no AI gateway."},
            }
        payload: Dict[str, Any] = {"tier": tier, "messages": messages, "temperature": temperature}
        if tools:
            payload["tools"] = tools
        if max_tokens:
            payload["max_tokens"] = max_tokens
        # One retry when the model provider did not answer (the Worker releases the held credit on failure,
        # so a retry never double-charges). Everything else is final.
        last: Dict[str, Any] = {}
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=100.0) as client:
                    res = await client.post(f"{self.base_url}/v1/gateway/chat", headers=self._headers(token), json=payload)
            except Exception as exc:
                logger.error(f"Cloud gateway unreachable: {exc}")
                last = {"ok": False, "error": {"code": "CLOUD_UNREACHABLE", "message": f"The NearDesk cloud did not answer: {exc}"}}
            else:
                if res.status_code == 200:
                    return res.json()
                last = self._error(res)
                if last["error"]["code"] not in ("near_ai_unreachable", "near_ai_error"):
                    return last
            if attempt == 0:
                await asyncio.sleep(2.0)
        return last

    async def budget(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        """Desk-wide spend against the ceiling, as the cloud sees it."""
        if not self.base_url:
            return None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"{self.base_url}/v1/budget", headers=self._headers(token))
            return res.json() if res.status_code == 200 else None
        except Exception:
            return None

    async def attestation(self, token: Optional[str], tier: str = "light") -> Dict[str, Any]:
        """TEE verdict for a tier's model. The cloud verifies the evidence (nonce, quote, GPUs); the board only relays it."""
        if not self.base_url:
            return {"ok": False, "error": {"code": "CLOUD_NOT_CONFIGURED", "message": "DESK_CLOUD_URL is not configured."}}
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                res = await client.get(f"{self.base_url}/v1/attestation", params={"tier": tier}, headers=self._headers(token))
        except Exception as exc:
            return {"ok": False, "error": {"code": "CLOUD_UNREACHABLE", "message": f"The NearDesk cloud did not answer: {exc}"}}
        if res.status_code != 200:
            return self._error(res)
        return res.json()


def summarize_attestation(v: Dict[str, Any]) -> Dict[str, Any]:
    """Compact form for the agent: the verdict, what failed, and who is trusted for what."""
    if not v.get("ok", True) and "checks" not in v:
        return v
    return {
        "tier": v.get("tier"),
        "model": v.get("model"),
        "confidential": bool(v.get("confidential")),
        "verified": bool(v.get("verified")),
        "failed_checks": [c["name"] for c in v.get("checks", []) if not c.get("ok")],
        "gpus": v.get("gpus"),
        "trust": v.get("trust"),
    }


cloud_gateway = CloudGateway()
