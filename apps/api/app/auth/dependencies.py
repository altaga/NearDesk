"""
FastAPI dependencies for the operator session.

The desk separates two things that used to be conflated:

- *Who is asking* -> the signed session issued by /v1/auth/verify after the
  server checked the wallet signature against the NEAR chain.
- *What hardware is connected* -> the board / device pairing state.

These dependencies only enforce the first. A missing or dead board never
blocks the operator session; a missing session never grants an action.
"""

from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException

from app.auth.session import verify_session_token


def require_session(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    """
    Validate the signed operator session issued by /v1/auth/verify.

    The session carries the operator identity, so every privileged action can
    be attributed to a real NEAR account.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing operator session token.")
    payload = verify_session_token(authorization.split(" ", 1)[1].strip())
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired operator session.")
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
