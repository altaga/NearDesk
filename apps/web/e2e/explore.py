from harness import *

acct = new_account()
with sync_playwright() as p:
    browser, ctx, page = open_desk(p, acct, mint(acct))
    msgs = []
    page.on("console", lambda m: msgs.append(f"{m.type}: {m.text[:140]}") if m.type in ("error", "warning") else None)
    page.goto(f"{WEB}/dashboard", wait_until="networkidle")
    page.wait_for_timeout(3000)
    print("URL:", page.url)
    print("TEXT:", text(page)[:1800])
    print("BUTTONS:", [b.inner_text().strip()[:40] for b in page.query_selector_all("button")][:40])
    print("shot:", shot(page, "00_dashboard_locked"))
    print("console:", msgs[:8])
    browser.close()
