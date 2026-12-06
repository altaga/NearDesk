"""
The throwaway board behind the desk's /judges path.

A sandbox session works only on a board started as a sandbox (SANDBOX_BOARD), only through the relay,
and only with the sandbox secret; that board in turn takes nothing else, and a normal board refuses a
sandbox session. Runs under pytest or directly: `python tests/test_sandbox_board.py`.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app.auth.session import issue_session_token, verify_session_token
from app.config import settings

SANDBOX_SECRET = "sandbox-test-secret-0123456789abcdef"
DESK_SECRET = "desk-test-secret-0123456789abcdefabc"
ACCOUNT = "b" * 64

from app.main import app  # noqa: E402

client = TestClient(app, client=("127.0.0.1", 50000), headers={"x-neardesk-via": "relay"})


try:
    import pytest

    @pytest.fixture(autouse=True)
    def _restore_settings():
        # Other test modules rely on the secret they set at import: put back what this one changes.
        secret, sandbox = settings.DESK_AUTH_SECRET, settings.SANDBOX_BOARD
        yield
        settings.DESK_AUTH_SECRET, settings.SANDBOX_BOARD = secret, sandbox
except ImportError:  # run directly
    pass


def _board(sandbox: bool, secret: str):
    settings.SANDBOX_BOARD = sandbox
    settings.DESK_AUTH_SECRET = secret


def _mint(secret: str, role: str, owner: bool = False) -> str:
    settings.DESK_AUTH_SECRET = secret
    return issue_session_token(ACCOUNT, "", role=role, is_owner=owner)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_sandbox_session_works_on_the_sandbox_board_and_owns_it():
    token = _mint(SANDBOX_SECRET, "judge_sandbox")
    _board(True, SANDBOX_SECRET)
    payload = verify_session_token(token)
    assert payload and payload["is_owner"] is True
    assert client.get("/v1/auth/session", headers=_auth(token)).status_code == 200
    # Unlike the read-only evaluator, the visitor may write: the guard in main.py does not apply.
    assert client.post("/v1/edge/files/write", headers=_auth(token), json={}).status_code != 403


def test_sandbox_session_is_refused_outside_the_relay():
    token = _mint(SANDBOX_SECRET, "judge_sandbox")
    _board(True, SANDBOX_SECRET)
    lan = TestClient(app, client=("192.168.1.50", 50000))
    assert lan.get("/v1/auth/session", headers=_auth(token)).status_code == 403


def test_a_normal_board_refuses_a_sandbox_session():
    token = _mint(SANDBOX_SECRET, "judge_sandbox")
    _board(False, SANDBOX_SECRET)
    assert verify_session_token(token) is None
    _board(False, DESK_SECRET)
    assert verify_session_token(token) is None


def test_the_sandbox_board_refuses_every_other_role():
    # Even a token signed with the sandbox secret cannot be an operator or a read-only evaluator there.
    _board(True, SANDBOX_SECRET)
    for role in ("operator_owner", "guest_fenced", "judge_readonly"):
        token = _mint(SANDBOX_SECRET, role, owner=True)
        _board(True, SANDBOX_SECRET)
        assert verify_session_token(token) is None, role


def test_the_desk_secret_does_not_open_the_sandbox_board():
    operator = _mint(DESK_SECRET, "operator_owner", owner=True)
    _board(True, SANDBOX_SECRET)
    assert verify_session_token(operator) is None
    forged = _mint(DESK_SECRET, "judge_sandbox")
    _board(True, SANDBOX_SECRET)
    assert verify_session_token(forged) is None


def test_a_sandbox_session_cannot_set_a_board_up():
    token = _mint(SANDBOX_SECRET, "judge_sandbox")
    _board(True, SANDBOX_SECRET)
    r = client.post("/v1/setup/cloud/pair", headers=_auth(token), json={})
    assert r.status_code == 403


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    settings.SANDBOX_BOARD = False
