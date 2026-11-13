from harness import *
import flow_onboarding

acct = new_account("e2e")
R = Results()
log = []
with sync_playwright() as p:
    # instrument by wrapping open_desk's page after creation
    orig = flow_onboarding.open_desk
    def patched(*a, **k):
        b, c, pg = orig(*a, **k)
        pg.on("response", lambda r: log.append((r.request.method, r.url.replace(WEB, "").replace("http://127.0.0.1:8000", "BOARD"), r.status)) if any(x in r.url for x in ("pair/claim", "registry", "cloud/pair", "setup/cloud")) else None)
        pg.on("requestfailed", lambda r: log.append(("FAILED", r.url[:90], r.failure)))
        return b, c, pg
    flow_onboarding.open_desk = patched
    out = flow_onboarding.run(p, R, acct)
    for row in log: print(row)
    s, fleet = api(BOARD, "GET", "/v1/fleet/registry", mint(acct, owner=True))
    print("registry count for", acct, "=", fleet.get("count"))
    print("TEXT:", text(out[2])[-500:])
    out[0].close()
