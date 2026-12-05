"""browser_open must refuse loopback / private / metadata hosts."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.browser.runtime import public_http_url_or_error


def test_public_https_ok():
    assert public_http_url_or_error("https://example.com/path") is None


def test_blocks_localhost_and_loopback():
    assert public_http_url_or_error("http://localhost:8000/") is not None
    assert public_http_url_or_error("http://127.0.0.1/") is not None


def test_blocks_metadata_and_link_local():
    assert public_http_url_or_error("http://metadata.google.internal/latest") is not None
    assert public_http_url_or_error("http://169.254.169.254/latest/meta-data/") is not None


def test_blocks_non_http_schemes():
    assert public_http_url_or_error("file:///etc/passwd") is not None
    assert public_http_url_or_error("ftp://example.com/") is not None


def test_challenge_cache_is_bounded():
    from app.auth import near_auth
    from app.auth.near_auth import MAX_ACTIVE_CHALLENGES, near_auth_manager

    near_auth.pairing_manager.get_status = lambda: {
        "board_id": "TESTBOARD",
        "near_owner": None,
        "authorized_operators": [],
    }
    near_auth._ACTIVE_CHALLENGES.clear()
    for i in range(MAX_ACTIVE_CHALLENGES + 40):
        near_auth_manager.generate_challenge(f"acct{i}.testnet")
    assert len(near_auth._ACTIVE_CHALLENGES) <= MAX_ACTIVE_CHALLENGES
