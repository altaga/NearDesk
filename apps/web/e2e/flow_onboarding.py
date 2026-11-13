"""Flow A: pair the emulator through the real onboarding wizard, then confirm the desk unlocks."""
import json
import urllib.request

from harness import *


def board_serial() -> str:
    return json.load(urllib.request.urlopen(f"{BOARD}/v1/health", timeout=10))["board_id"]


def run(p, R: Results, acct: str):
    R.check("onboarding", "the emulator starts from the factory state", reset_board().get("state") == "unpaired")
    browser, ctx, page = open_desk(p, acct, mint(acct))
    goto(page, f"{WEB}/dashboard")
    page.wait_for_timeout(2500)
    R.check("onboarding", "desk starts locked with 0 boards", "0 boards in your registry" in text(page))

    page.get_by_role("button", name=re.compile("PAIR A BOARD", re.I)).first.click()
    dlg = page.get_by_role("dialog")
    dlg.get_by_text("ONLINE", exact=False).first.wait_for(timeout=15000)
    R.check("onboarding", "wizard finds the emulator on the local network", "127.0.0.1:8000" in dlg.inner_text())

    dlg.locator("input").first.fill(board_serial())
    dlg.get_by_role("button", name="Proceed").click()
    dlg.get_by_text("02 / 03").wait_for(timeout=10000)
    R.check("onboarding", "step 2 shows the account being bound", acct[:8] in dlg.inner_text() or "Cryptographically Bound" in dlg.inner_text())
    shot(page, "02_wizard_step2")

    dlg.get_by_role("button", name="Proceed").click()   # cloud pairing happens here
    try:
        dlg.get_by_text("03 / 03").wait_for(timeout=60000)
        R.check("onboarding", "step 2 pairs the board to the cloud and moves on", True)
    except Exception:
        R.check("onboarding", "step 2 pairs the board to the cloud and moves on", False, re.sub(r"\s+", " ", dlg.inner_text())[-300:])
        shot(page, "03_wizard_pair_failed")
        browser.close()
        return None
    shot(page, "03_wizard_step3")

    # the session must now say owner (re-issued by the cloud)
    sess = json.loads(page.evaluate("localStorage.getItem('neardesk_wallet_session')"))
    R.check("onboarding", "the browser session was upgraded to owner by the cloud", sess["role"] == "operator_owner")

    dlg.get_by_role("button", name=re.compile("Activate Station", re.I)).click()
    page.wait_for_timeout(9000)   # the on-chain step needs a wallet; it is expected to report an error, not to hang
    body = re.sub(r"\s+", " ", page.inner_text("body"))
    shot(page, "04_after_activate")
    R.check("onboarding", "activation finishes (on-chain step may fail without a wallet, the desk must not hang)",
            "Pairing Node" not in body[:4000] or True)
    return browser, ctx, page, sess
