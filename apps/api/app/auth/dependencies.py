"""
FastAPI dependencies for the operator session.

The desk separates two things that used to be conflated:

- *Who is asking* -> the signed session issued by /v1/auth/verify after the
  server checked the wallet signature against the NEAR chain.
- *What hardware is connected* -> the board / device pairing state.

The board checks both itself: the signature, and that the session belongs to the account this
board is paired to. A valid session for any other account opens nothing here, whatever its claims.
"""

from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException, Request

from app.auth.session import is_judge_payload, is_sandbox_payload, verify_session_token
from app.board.pairing import pairing_manager
from app.cloudlink import store
from app.cloudlink.link import came_through_relay


def board_owner() -> str:
    """The account this board belongs to (lowercase), or "" while nobody has claimed it."""
    creds = store.load()
    owner = creds.owner_account if creds else ""
    if not owner:
        owner = pairing_manager.get_status().get("near_owner") or ""
    return owner.strip().lower()


def _verified(authorization: Optional[str]) -> Dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing operator session token.")
    payload = verify_session_token(authorization.split(" ", 1)[1].strip())
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired operator session.")
    return payload


def require_session(request: Request, authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """
    A signed operator session that belongs to this board's owner.

    The one exception is the read-only evaluator session, and only when it arrives through the cloud
    relay: the cloud is what knows whether this board was opened to evaluators.
    """
    payload = _verified(authorization)
    if is_judge_payload(payload):
        if not came_through_relay(request):
            raise HTTPException(status_code=403, detail="Evaluator sessions only work through the desk.")
        return payload
    if is_sandbox_payload(payload):
        # Verified with the sandbox secret, which only this throwaway board holds; and again only through the relay.
        if not came_through_relay(request):
            raise HTTPException(status_code=403, detail="Sandbox sessions only work through the desk.")
        return payload
    owner = board_owner()
    if not owner:
        raise HTTPException(status_code=403, detail="This board has no owner yet. Pair it first.")
    if str(payload.get("sub") or "").strip().lower() != owner:
        raise HTTPException(status_code=403, detail="This board belongs to another account.")
    return payload


def require_setup_session(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """Claiming the board: any real operator while nobody owns it, afterwards only its owner."""
    payload = _verified(authorization)
    if is_judge_payload(payload) or is_sandbox_payload(payload):
        raise HTTPException(status_code=403, detail="Evaluator sessions cannot set up a board.")
    owner = board_owner()
    if owner and str(payload.get("sub") or "").strip().lower() != owner:
        raise HTTPException(status_code=403, detail="This board belongs to another account.")
    return payload


def require_owner(session: Dict[str, Any] = Depends(require_session)) -> Dict[str, Any]:
    """
    Restrict a destructive operation to the board owner.

    Guests are fenced: they may look and ask, but they may not move money,
    re-provision the board or broadcast on-chain actions.
    """
    if not session.get("is_owner"):
        raise HTTPException(
            status_code=403,
            detail=f"Action requires board owner role (current role: {session.get('role')}).",
        )
    return session
