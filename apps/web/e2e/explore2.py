from harness import *

acct = new_account()
with sync_playwright() as p:
    browser, ctx, page = open_desk(p, acct, mint(acct))
    page.goto(f"{WEB}/dashboard", wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.get_by_role("button", name=re.compile("PAIR A BOARD", re.I)).first.click()
    page.wait_for_timeout(4000)
    dlg = page.get_by_role("dialog")
    print("WIZARD:", re.sub(r"\s+", " ", dlg.inner_text())[:1200])
    print("INPUTS:", [(i.get_attribute("placeholder"), i.input_value()) for i in dlg.locator("input").all()])
    print("BUTTONS:", [b.inner_text().strip()[:40] for b in dlg.locator("button").all()])
    print("shot:", shot(page, "01_wizard_step1"))
    browser.close()
