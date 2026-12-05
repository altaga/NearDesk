"""
Operator sign-in hardening.

Covers the properties the login must keep before the desk goes to mainnet:
a wallet signature is only accepted when it is a strict NEP-413 signature over
the challenge this server issued, by a FullAccess on-chain key, once; and a
weak or missing session secret refuses to mint or accept sessions.

Runs under pytest or directly: `python tests/test_auth_hardening.py`.
"""

import asyncio
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cryptography.hazmat.primitives.asymmetric import ed25519

from app.auth import near_auth
from app.auth.near_auth import near_auth_manager, nep413_digest
from app.auth.session import issue_session_token, verify_session_token
from app.config import settings
from app.near_chain.onchain import b58encode


class _Key:
    def __init__(self):
        self.priv = ed25519.Ed25519PrivateKey.generate()
        raw = self.priv.public_key().public_bytes_raw()
        self.public = "ed25519:" + b58encode(raw)

    def nep413(self, chal):
        digest = nep413_digest(
            chal["challenge"], base64.b64decode(chal["sign_nonce"]), chal["recipient"], None
        )
        return base64.b64encode(self.priv.sign(digest)).decode()

    def raw(self, chal):
        return base64.b64encode(self.priv.sign(chal["challenge"].encode())).decode()


ACCOUNT = "operator.testnet"


def _setup(keys_on_chain):
    """Isolate the manager from the chain and from the real pairing file."""

    async def fake_keys(account_id, rpc_url):
        return keys_on_chain

    near_auth_manager._fetch_onchain_access_keys = fake_keys
    near_auth.pairing_manager.get_status = lambda: {
        "board_id": "TESTBOARD",
        "near_owner": ACCOUNT,
        "authorized_operators": [ACCOUNT],
    }
    near_auth.pairing_manager.claim_board = lambda **kw: None
    settings.DESK_AUTH_SECRET = "a-test-secret-that-is-long-enough-123"


def _login(key, chal, signature, **over):
    args = dict(
        account_id=ACCOUNT,
        public_key=key.public,
        signature=signature,
        nonce=chal["nonce"],
        network="testnet",
        sign_nonce=chal["sign_nonce"],
        recipient=chal["recipient"],
    )
    args.update(over)
    return asyncio.run(near_auth_manager.verify_signature(**args))


def test_valid_nep413_signature_logs_in_and_session_is_verifiable():
    key = _Key()
    _setup([key.public])
    chal = near_auth_manager.generate_challenge(ACCOUNT)
    res = _login(key, chal, key.nep413(chal))
    assert res["verified"] is True and res["is_owner"] is True
    assert "token" not in res  # RFC 10017: board verify must not return a Bearer
    # Sessions are minted by the desk BFF; board verify only proves the wallet.
    token = issue_session_token(ACCOUNT, key.public, role="operator_owner", is_owner=True)
    session = verify_session_token(token)
    assert session and session["sub"] == ACCOUNT and session["pk"] == key.public


def test_challenge_is_single_use():
    key = _Key()
    _setup([key.public])
    chal = near_auth_manager.generate_challenge(ACCOUNT)
    sig = key.nep413(chal)
    assert _login(key, chal, sig)["verified"] is True
    assert _login(key, chal, sig)["verified"] is False  # replay


def test_raw_signature_over_message_is_rejected():
    key = _Key()
    _setup([key.public])
    chal = near_auth_manager.generate_challenge(ACCOUNT)
    assert _login(key, chal, key.raw(chal))["verified"] is False


def test_signature_for_another_audience_is_rejected():
    key = _Key()
    _setup([key.public])
    chal = near_auth_manager.generate_challenge(ACCOUNT)
    other = dict(chal, recipient="some-other-dapp")
    assert _login(key, chal, key.nep413(other))["verified"] is False


def test_tampered_sign_nonce_is_rejected():
    key = _Key()
    _setup([key.public])
    chal = near_auth_manager.generate_challenge(ACCOUNT)
    forged = base64.b64encode(b"\x01" * 32).decode()
    sig = key.nep413(dict(chal, sign_nonce=forged))
    assert _login(key, chal, sig, sign_nonce=forged)["verified"] is False


def test_key_not_on_chain_is_rejected():
    key, stranger = _Key(), _Key()
    _setup([key.public])
    chal = near_auth_manager.generate_challenge(ACCOUNT)
    assert _login(stranger, chal, stranger.nep413(chal))["verified"] is False


def test_empty_onchain_keys_reject_even_implicit_accounts():
    """An unused keypair whose hex is the account id still needs a FullAccess key on chain."""
    key = _Key()
    account = key.public.replace("ed25519:", "")
    # Derive hex account from the raw pubkey when possible; otherwise use named account with empty keys.
    try:
        from app.near_chain.onchain import b58decode
        account = b58decode(key.public.replace("ed25519:", "")).hex()
    except Exception:
        account = ACCOUNT
    _setup([])  # chain answered: no keys
    near_auth.pairing_manager.get_status = lambda: {
        "board_id": "TESTBOARD",
        "near_owner": account,
        "authorized_operators": [account],
    }
    chal = near_auth_manager.generate_challenge(account)
    res = _login(key, chal, key.nep413(chal), account_id=account)
    assert res["verified"] is False
    assert res.get("code") == "ACCOUNT_NOT_ONCHAIN"


def test_only_full_access_keys_count():
    """The chain query must drop FunctionCall keys before they reach the check."""
    import httpx

    class _Resp:
        status_code = 200

        def json(self):
            return {
                "result": {
                    "keys": [
                        {"public_key": "ed25519:FULL", "access_key": {"permission": "FullAccess"}},
                        {
                            "public_key": "ed25519:LIMITED",
                            "access_key": {"permission": {"FunctionCall": {"receiver_id": "x"}}},
                        },
                    ]
                }
            }

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            return _Resp()

    original = httpx.AsyncClient
    httpx.AsyncClient = _Client
    try:
        manager = near_auth.NearAuthManager()
        keys = asyncio.run(manager._fetch_onchain_access_keys("someone.testnet", "http://rpc"))
    finally:
        httpx.AsyncClient = original
    assert keys == ["ed25519:FULL"]


def test_weak_session_secret_refuses_sessions():
    for weak in ("", "neardesk_local_secret", "short"):
        settings.DESK_AUTH_SECRET = weak
        try:
            issue_session_token("a.testnet", "ed25519:x")
        except RuntimeError:
            pass
        else:
            raise AssertionError(f"issued a session with weak secret {weak!r}")
        assert verify_session_token("e30.AAAA") is None
    settings.DESK_AUTH_SECRET = "a-test-secret-that-is-long-enough-123"


def test_forged_and_expired_sessions_are_rejected():
    settings.DESK_AUTH_SECRET = "a-test-secret-that-is-long-enough-123"
    token = issue_session_token("a.testnet", "ed25519:x", role="operator_owner", is_owner=True)
    assert verify_session_token(token)
    body, sig = token.split(".")
    assert verify_session_token(body + "." + ("B" if sig[0] == "A" else "A") + sig[1:]) is None
    settings.DESK_AUTH_SECRET = "another-secret-that-is-long-enough-456"
    assert verify_session_token(token) is None  # signed with a different secret


def _board_client(owner: str):
    """The real app, on a board that is paired to `owner` ("" = nobody)."""
    from fastapi.testclient import TestClient

    from app.auth import dependencies
    from app.main import app

    settings.DESK_AUTH_SECRET = "a-test-secret-that-is-long-enough-123"
    dependencies.store.load = lambda: None
    dependencies.pairing_manager.get_status = lambda: {"board_id": "TESTBOARD", "near_owner": owner}
    return TestClient(app)


def _bearer_for(account: str) -> dict:
    token = issue_session_token(account, "ed25519:x", role="operator_owner", is_owner=True)
    return {"Authorization": f"Bearer {token}"}


def _isolated(check):
    from app.auth import dependencies

    load, status = dependencies.store.load, dependencies.pairing_manager.get_status
    try:
        check()
    finally:
        dependencies.store.load, dependencies.pairing_manager.get_status = load, status


def test_board_refuses_an_owner_session_of_another_account():
    def check():
        client = _board_client(ACCOUNT)
        stranger = _bearer_for("stranger.testnet")  # authentic, and "owner" of some other board
        for path in ("/v1/auth/session", "/v1/edge/files", "/v1/approvals", "/v1/vault"):
            assert client.get(path, headers=stranger).status_code == 403, path
        assert client.post("/v1/board/terminal", headers=stranger, json={"command": "id"}).status_code == 403
        assert client.post("/v1/pair/claim", headers=stranger, json={"board_id": "TESTBOARD"}).status_code == 403
        assert client.get("/v1/auth/session", headers=_bearer_for(ACCOUNT)).status_code == 200

    _isolated(check)


def test_unclaimed_board_opens_nothing_but_setup():
    def check():
        client = _board_client("")
        someone = _bearer_for("someone.testnet")
        assert client.get("/v1/edge/files", headers=someone).status_code == 403
        assert client.post("/v1/board/terminal", headers=someone, json={"command": "id"}).status_code == 403

    _isolated(check)


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print("FAIL", name, "->", repr(exc))
    sys.exit(1 if failed else 0)
