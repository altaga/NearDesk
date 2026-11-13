from harness import *
import flow_onboarding
acct = new_account("e2e"); R = Results()
with sync_playwright() as p:
    browser, ctx, page, sess = flow_onboarding.run(p, R, acct)
    s, fleet = api(BOARD, "GET", "/v1/fleet/registry", sess["token"])
    stub_chain_registry(page, acct, fleet["boards"][0])
    for old in api(CLOUD, "GET", "/v1/relay/approvals", sess["token"])[1] or []:
        api(CLOUD, "POST", f"/v1/relay/approvals/{old['id']}/resolve", sess["token"], {"approved": False, "resolved_by": acct})
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(3000)
    page.locator('aside button[title="Chat"]').first.click(); page.wait_for_timeout(1000)
    box = page.get_by_placeholder(re.compile("Instruct Nova"))
    box.fill("Run `uname -a` on the board"); box.press("Enter")
    page.wait_for_function("() => document.body.innerText.includes('needs your approval')", timeout=90000)
    page.get_by_role("button", name=re.compile(r"\d+ Action", re.I)).first.click(); page.wait_for_timeout(1000)
    page.get_by_role("button", name=re.compile("Authorize", re.I)).first.click()
    page.wait_for_timeout(5000)
    dlg = page.get_by_role("dialog")
    print("DIALOG after authorize:", re.sub(r"\s+", " ", dlg.inner_text())[:600] if dlg.count() else "(closed)")
    shot(page, "debug_after_authorize")
    page.get_by_label("Close approval queue").click(); page.wait_for_timeout(800)
    print("BODY has uname output:", "Linux jetson-nano" in text(page))
    print("CHAT tail:", [re.sub(r"\s+"," ",m)[:200] for m in page.locator("div.max-w-3xl").all_inner_texts()][-1:])
    # the Edge Board Terminal drawer at the bottom
    page.get_by_role("button", name=re.compile("Edge Board Terminal")).first.click(); page.wait_for_timeout(1500)
    print("TERMINAL DRAWER has output:", "Linux jetson-nano" in text(page))
    print("DRAWER text:", text(page)[-500:])
    shot(page, "debug_terminal_drawer")
    browser.close()
