from harness import *
import flow_onboarding

acct = new_account("e2e")
R = Results()
with sync_playwright() as p:
    out = flow_onboarding.run(p, R, acct)
    browser, ctx, page, sess = out
    tok = sess["token"]
    s, fleet = api(BOARD, "GET", "/v1/fleet/registry", tok)
    entry = fleet["boards"][0]
    stub_chain_registry(page, acct, entry)
    goto(page, f"{WEB}/dashboard")
    page.wait_for_timeout(4000)
    print("UNLOCKED TEXT:", text(page)[:700])
    nav = page.locator("aside button")
    print("RAIL:", [(b.get_attribute("title") or b.inner_text()).strip()[:20] for b in nav.all()])
    shot(page, "06_unlocked")
    browser.close()
