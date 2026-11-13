from harness import *
import flow_onboarding

acct = new_account("e2e")
R = Results()
with sync_playwright() as p:
    out = flow_onboarding.run(p, R, acct)
    browser, ctx, page, sess = out
    s, fleet = api(BOARD, "GET", "/v1/fleet/registry", sess["token"])
    stub_chain_registry(page, acct, fleet["boards"][0])
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(3500)
    for view in ["Chat", "Machine", "Board", "NEAR Hub", "Library", "Fleet"]:
        page.locator(f'aside button[title="{view}"]').first.click()
        page.wait_for_timeout(2500)
        main = page.locator("main, div.flex-1").last
        print(f"\n===== {view} =====")
        print("TEXT:", text(page)[:650])
        print("PLACEHOLDERS:", [i.get_attribute("placeholder") for i in page.locator("input, textarea").all() if i.is_visible()][:8])
        print("BUTTONS:", [b.inner_text().strip()[:22] for b in page.locator("button").all() if b.is_visible() and b.inner_text().strip()][:30])
        shot(page, f"view_{view.replace(' ', '_')}")
    browser.close()
