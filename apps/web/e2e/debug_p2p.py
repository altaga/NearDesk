from harness import *
import flow_onboarding
acct = new_account("e2e"); R = Results()
with sync_playwright() as p:
    browser, ctx, page, sess = flow_onboarding.run(p, R, acct)
    s, fleet = api(BOARD, "GET", "/v1/fleet/registry", sess["token"])
    stub_chain_registry(page, acct, fleet["boards"][0])
    logs = []
    page.on("console", lambda m: logs.append(f"{m.type}: {m.text[:150]}"))
    calls = []
    page.on("response", lambda r: calls.append((r.request.method, r.url.replace(WEB, "")[:60], r.status)) if "webrtc" in r.url else None)
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(3000)
    btn = page.get_by_role("button", name=re.compile("P2P"))
    print("before:", btn.first.inner_text())
    btn.first.click()
    for i in range(8):
        page.wait_for_timeout(3000)
        print(f"t+{(i+1)*3}s:", [b.inner_text().strip() for b in page.get_by_role("button", name=re.compile("P2P")).all()])
    print("webrtc calls:", calls)
    print("console:", [l for l in logs if "rtc" in l.lower() or "p2p" in l.lower() or "ice" in l.lower() or l.startswith("error")][:8])
    shot(page, "debug_p2p")
    browser.close()
