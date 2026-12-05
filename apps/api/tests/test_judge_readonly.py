"""
The evaluator session of the desk's /judging path is read-only.

An authentic judge_readonly token may read and start a chat; it may not change files, run
commands, approve, pair or swap, neither over HTTP nor through the agent's tools. Runs under
pytest or directly: `python tests/test_judge_readonly.py`.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app.auth.session import issue_session_token
from app.chat.desk_tools import dispatch_tool
from app.config import settings

settings.DESK_AUTH_SECRET = "judge-test-secret-0123456789abcdef"
ACCOUNT = "a" * 64

from app.main import app  # noqa: E402  (after the secret is set)

# Evaluators reach a board only through its relay link: loopback, with the link's header.
client = TestClient(app, client=("127.0.0.1", 50000), headers={"x-neardesk-via": "relay"})


def _judge() -> str:
    return issue_session_token(ACCOUNT, "", role="judge_readonly", is_owner=False)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_judge_may_read():
    r = client.get("/v1/ops/events", headers=_auth(_judge()))
    assert r.status_code == 200


def test_judge_may_start_a_chat_but_nothing_else():
    h = _auth(_judge())
    assert client.post("/v1/chat/sessions", headers=h).status_code == 200
    for path in (
        "/v1/edge/files/write",
        "/v1/edge/files/delete",
        "/v1/jobs/enqueue",
        "/v1/approvals/abc123/resolve",
        "/v1/board/terminal",
        "/v1/near/intents/prepare",
        "/v1/memory",
        "/v1/chat",
        "/v1/chat/sessions/abcd/rename",
    ):
        r = client.post(path, headers=h, json={})
        assert r.status_code == 403, (path, r.status_code)


def test_judge_is_refused_outside_the_relay():
    lan = TestClient(app, client=("192.168.1.50", 50000))
    for headers in (_auth(_judge()), {**_auth(_judge()), "x-neardesk-via": "relay"}):
        assert lan.get("/v1/ops/events", headers=headers).status_code == 403


def test_a_forged_judge_claim_is_not_a_judge():
    # An invalid token must not be treated as an evaluator (nor as anyone): it is simply refused.
    r = client.post("/v1/edge/files/write", headers=_auth("not.a.token"), json={})
    assert r.status_code in (401, 422)


def test_agent_tools_are_read_only_for_a_judge():
    token = _judge()
    for tool, args in (
        ("execute_command", {"command": "id"}),
        ("write_file", {"path": "x.txt", "content": "x"}),
        ("start_job", {"name": "j", "command": "id"}),
        ("near_swap_prepare", {"asset_in": "NEAR", "asset_out": "USDC@eth", "amount_in": "1"}),
        ("browser_open", {"url": "https://example.com"}),
    ):
        out = asyncio.run(dispatch_tool(tool, args, token, None))
        assert out.get("ok") is False and "read-only" in out.get("error", ""), (tool, out)
    # reads still work
    assert "read-only" not in str(asyncio.run(dispatch_tool("list_jobs", {}, token, None)))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
