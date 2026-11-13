import sys
from harness import *
import flow_onboarding

R = Results()
acct = new_account("e2e")
print("test account:", acct)
with sync_playwright() as p:
    out = flow_onboarding.run(p, R, acct)
    if out:
        browser, ctx, page, sess = out
        goto(page, f"{WEB}/dashboard")
        page.wait_for_timeout(4000)
        body = text(page)
        R.check("onboarding", "after pairing the desk is unlocked (more than the fleet view)", "Your hardware registry is empty" not in body, body[:160])
        shot(page, "05_desk_unlocked")
        print("BODY:", body[:900])
        print("BUTTONS:", [b.inner_text().strip()[:30] for b in page.query_selector_all("button")][:50])
        browser.close()
sys.exit(0 if R.summary() else 1)
