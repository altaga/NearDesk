"""
Check that the web app accepts a session token issued by the desk API.

Run: .venv\\Scripts\\python.exe scripts\\check_session_interop.py
"""

import json
import sys
import urllib.request
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from app.auth.session import issue_session_token  # noqa: E402

WEB = "http://localhost:3001"


def main() -> int:
    token = issue_session_token(
        account_id="neardesk-op-7708.testnet",
        public_key="ed25519:8fzv1QKfaznsM9oS8CLHMCDp7HkfGegJULZYwCcT1V5",
        role="operator_owner",
        is_owner=True,
        network="testnet",
    )
    print("token issued by the API:", token[:24], "...")

    for path in ("/v1/auth/wallet/session", "/v1/registry"):
        req = urllib.request.Request(f"{WEB}{path}")
        req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                body = res.read().decode("utf-8")
                print(f"{path} -> {res.status} {body[:220]}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8")
            print(f"{path} -> {exc.code} {body[:220]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
