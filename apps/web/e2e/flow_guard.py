"""A board that already belongs to someone else must not look 'paired' to a second account."""
import sys
from harness import *

R = Results()
owner, intruder = new_account("owner"), new_account("intruder")
with sync_playwright() as p:
    reset_board()
    # the owner pairs the board for real (local code + claim through the cloud)
    code = api(BOARD, "POST", "/v1/setup/cloud/pair", mint(owner))[1]["code"]
    s, claim = api(CLOUD, "POST", "/v1/pair/claim", mint(owner), {"code": code})
    for _ in range(25):
        if api(BOARD, "GET", "/v1/setup/cloud", mint(owner))[1].get("state") == "online": break
        time.sleep(1.5)
    R.check("guard", "the board is paired to its owner", s == 200)

    browser, ctx, page = open_desk(p, intruder, mint(intruder))
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(2500)
    page.get_by_role("button", name=re.compile("PAIR A BOARD", re.I)).first.click()
    dlg = page.get_by_role("dialog")
    dlg.get_by_text("ONLINE", exact=False).first.wait_for(timeout=15000)
    dlg.locator("input").first.fill(api(BOARD, "GET", "/v1/health", mint(intruder))[1]["board_id"])
    dlg.get_by_role("button", name="Proceed").click()
    dlg.get_by_text("02 / 03").wait_for(timeout=10000)
    dlg.get_by_role("button", name="Proceed").click()
    page.wait_for_timeout(6000)
    body = re.sub(r"\s+", " ", dlg.inner_text())
    shot(page, "guard_other_owner")
    R.check("guard", "a second account is told the board belongs to someone else (not 'paired')", "already paired to" in body and owner in body and "03 / 03" not in body, body[-220:])
    sess = json.loads(page.evaluate("localStorage.getItem('neardesk_wallet_session')"))
    R.check("guard", "the intruder's session was NOT upgraded to owner", sess["role"] == "guest_fenced")
    R.check("guard", "the intruder still cannot reach the board", api(CLOUD, "GET", "/v1/relay/health", mint(intruder))[0] == 404)
    browser.close()

reset_board()
sys.exit(0 if R.summary() else 1)
