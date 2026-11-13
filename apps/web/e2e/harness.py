"""
Playwright harness for the desk (Python, uses the Chromium already installed on this machine).

It serves nothing itself: start the web app first
    cd apps/web && DESK_CLOUD_URL=<worker> DESK_AUTH_SECRET=<secret> npx next start -p 3100
and the emulator (apps/board-emu, docker compose up). Everything the desk does goes through the
real cloud relay; only the sign-in is injected (a session signed with the desk secret for a test
account), because a headless browser has no Meteor wallet.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

WEB = os.environ.get("WEB", "http://127.0.0.1:3100")
BOARD = os.environ.get("BOARD", "http://127.0.0.1:8000")
CLOUD = os.environ.get("CLOUD", "https://neardesk-cloud.devops-640.workers.dev")
SHOTS = Path(os.environ.get("SHOTS", Path(__file__).parent / "shots"))
SHOTS.mkdir(parents=True, exist_ok=True)


def desk_secret() -> str:
    env = Path(__file__).resolve().parents[2] / "cloud" / ".dev.vars"
    for line in env.read_text(encoding="utf8").splitlines():
        if line.startswith("DESK_AUTH_SECRET="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("DESK_AUTH_SECRET not found in apps/cloud/.dev.vars")


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def mint(account: str, owner: bool = False, ttl: int = 7200) -> str:
    now = int(time.time())
    payload = {
        "exp": now + ttl, "iat": now, "is_owner": owner, "network": "testnet", "pk": "ed25519:test",
        "role": "operator_owner" if owner else "guest_fenced", "sub": account,
    }
    body = _b64u(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    return body + "." + _b64u(hmac.new(desk_secret().encode(), body.encode(), hashlib.sha256).digest())


def stored_session(account: str, token: str, owner: bool = False) -> dict:
    now = int(time.time() * 1000)
    return {
        "connected": True, "account_id": account, "network": "testnet", "provider": "meteor", "balance_near": 0,
        "public_key": "ed25519:test", "signature": "e2e-injected", "token": token,
        "role": "operator_owner" if owner else "guest_fenced", "fencing_mode": "on_chain_ed25519",
        "verified_at": now, "connected_at": now,
    }


class Results:
    def __init__(self):
        self.rows = []

    def check(self, area: str, name: str, ok: bool, detail: str = ""):
        self.rows.append((area, name, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'}  [{area}] {name}" + (f"  - {detail}" if detail else ""), flush=True)

    def summary(self):
        failed = [r for r in self.rows if not r[2]]
        print(f"\n{len(self.rows) - len(failed)}/{len(self.rows)} passed")
        return not failed


def new_account(prefix: str = "e2e") -> str:
    return f"{prefix}-{secrets.token_hex(3)}.testnet"


def open_desk(playwright, account: str, token: str, owner: bool = False, headless: bool = True):
    browser = playwright.chromium.launch(headless=headless)
    # Chrome asks the user, once, to let a public page reach a device on their own network (the board
    # during setup). A headless run cannot click that prompt, so grant it the way a person would.
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["local-network-access"])
    page = ctx.new_page()
    page.goto(f"{WEB}/login", wait_until="domcontentloaded")
    page.evaluate(
        "([k, v]) => localStorage.setItem(k, v)",
        ["neardesk_wallet_session", json.dumps(stored_session(account, token, owner))],
    )
    return browser, ctx, page


def shot(page, name: str) -> str:
    path = SHOTS / f"{name}.png"
    page.screenshot(path=str(path), full_page=False)
    return str(path)


TESTNET_SEEN = set()


def text(page) -> str:
    out = re.sub(r"\s+", " ", page.inner_text("body"))
    if os.environ.get("SCAN_TESTNET"):
        # account names such as alice.testnet are the person's own data; any OTHER mention is a label
        for m in re.finditer(r"[^ ]{0,24} ?testnet[^ ]{0,12}", out, re.I):
            if not re.search(r"\.testnet", m.group(0), re.I):
                TESTNET_SEEN.add(m.group(0).strip())
    return out


def api(base: str, method: str, path: str, token: str, body=None, timeout: int = 60):
    """HTTP helper for the checks that talk to the board or the cloud directly (sets a UA: Cloudflare blocks urllib's)."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"content-type": "application/json", "authorization": "Bearer " + token, "user-agent": "neardesk-e2e/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="ignore")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw[:300]}


def stub_chain_registry(page, account: str, board_entry: dict):
    """
    TEST-SIDE ONLY. The desk unlocks when the on-chain registry lists a board, which needs a wallet
    signature a headless browser cannot give. This answers GET /v1/registry in the browser as if the
    chain had been anchored. Everything else (cloud relay, board, AI gateway) is real.
    """
    body = {"operator": account, "boards": [board_entry], "count": 1}
    page.route("**/v1/registry", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
               if route.request.method == "GET" else route.continue_())


def reset_board():
    """Return the emulator to the factory state (unlinked, no owner), whoever it was paired to."""
    st = api(BOARD, "GET", "/v1/setup/cloud", mint("reset.testnet"))[1]
    if st.get("linked") and st.get("owner_account"):
        tok = mint(st["owner_account"], owner=True)
        if st.get("device_id"):
            api(CLOUD, "DELETE", f"/v1/devices/{st['device_id']}", tok)
        api(BOARD, "DELETE", "/v1/setup/cloud", tok)
        time.sleep(1.5)
    return api(BOARD, "GET", "/v1/setup/cloud", mint("reset.testnet"))[1]


def goto(page, url: str, tries: int = 3):
    """page.goto that survives a client-side redirect aborting the first navigation."""
    for i in range(tries):
        try:
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_load_state("networkidle", timeout=20000)
            return
        except Exception as exc:  # noqa: BLE001
            if i == tries - 1:
                raise
            page.wait_for_timeout(1500)
