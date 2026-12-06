"""
Signed operator sessions.

The web desk asks the wallet to sign a challenge, the server verifies that
signature against the NEAR chain and hands back a *session*: a token that says
who the operator is and what they may do.

The token is signed with HMAC-SHA256 using DESK_AUTH_SECRET, so the browser
cannot forge one. It carries the operator identity (account, role, owner flag)
that every privileged endpoint uses to scope the action. Device connections are
a separate concern: the session says who is asking, not what hardware is
plugged in.
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional

from app.config import settings

TOKEN_TTL_SECONDS = 86400  # 24 hours


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


INSECURE_SECRETS = {"", "neardesk_local_secret", "neardesk_operator_secret_change_me"}


def _secret() -> bytes:
    """
    The HMAC secret behind every session.

    Fails closed: a missing, default or short secret would let anyone who can
    read the public repo forge an operator session.
    """
    secret = settings.DESK_AUTH_SECRET or ""
    if secret in INSECURE_SECRETS or len(secret) < 16:
        raise RuntimeError(
            "DESK_AUTH_SECRET is missing or insecure. Refusing to issue or verify sessions."
        )
    return secret.encode("utf-8")


def issue_session_token(
    account_id: str,
    public_key: str,
    role: str = "guest_fenced",
    is_owner: bool = False,
    network: str = "testnet",
) -> str:
    """Mint a signed session for a verified operator."""
    now = int(time.time())
    payload: Dict[str, Any] = {
        "sub": account_id,
        "pk": public_key,
        "role": role,
        "is_owner": is_owner,
        "network": network,
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(_secret(), body.encode("utf-8"), hashlib.sha256).digest()
    return f"{body}.{_b64e(signature)}"


def verify_session_token(token: str) -> Optional[Dict[str, Any]]:
    """
    Return the session payload if the token is authentic and unexpired.

    None means: forged, tampered, malformed or expired.
    """
    if not token or "." not in token:
        return None
    body, _, signature_b64 = token.partition(".")
    try:
        expected = hmac.new(_secret(), body.encode("utf-8"), hashlib.sha256).digest()
    except RuntimeError:
        return None
    try:
        provided = _b64d(signature_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected, provided):
        return None
    try:
        payload = json.loads(_b64d(body).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or not payload.get("sub"):
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    role = payload.get("role")
    if role not in KNOWN_ROLES:
        return None
    # A sandbox board takes sandbox sessions only, and every other board refuses them: the two never mix.
    if settings.SANDBOX_BOARD != (role == SANDBOX_ROLE):
        return None
    # Evaluators are never owners, even if a mistyped mint set the flag.
    if role == JUDGE_ROLE:
        payload["is_owner"] = False
    # The visitor owns this throwaway board and nothing else.
    if role == SANDBOX_ROLE:
        payload["is_owner"] = True
    return payload


# The evaluator session the desk's /judging path mints: read-only, demo boards only.
JUDGE_ROLE = "judge_readonly"
# The /judges desk: a full session on the throwaway board, signed with a secret of its own.
SANDBOX_ROLE = "judge_sandbox"
KNOWN_ROLES = {"operator_owner", "guest_fenced", JUDGE_ROLE, SANDBOX_ROLE}


def is_sandbox_payload(payload: Optional[Dict[str, Any]]) -> bool:
    return bool(payload) and payload.get("role") == SANDBOX_ROLE


def is_judge_payload(payload: Optional[Dict[str, Any]]) -> bool:
    return bool(payload) and payload.get("role") == JUDGE_ROLE


def is_judge_token(token: Optional[str]) -> bool:
    """True when the token is an authentic evaluator session."""
    return is_judge_payload(verify_session_token(token or ""))
