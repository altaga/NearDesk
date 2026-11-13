"""
The whole identity flow in the real UI, with a wallet that is ours injected in the browser (it answers
signMessage the way Meteor would), against NEAR testnet and the real registry contract. No chain stub.
"""
import subprocess
import sys

from harness import *
from chainkit import Wallet, chain_view, independent_verify, nep413_digest, REGISTRY, container_call, forge_registration

R = Results()
w = Wallet()
ME = w.account
print("test wallet:", ME)


def container_py(code: str, payload: dict):
    r = subprocess.run(["docker", "exec", "-i", "neardesk-jetson-nano", "python", "-c", code], input=json.dumps(payload),
                       capture_output=True, text=True, encoding="utf8", env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    return r.stdout.strip()[-600:] or r.stderr.strip()[-400:]


CALL = '''
import sys, json, asyncio
sys.path.insert(0, "/opt/neardesk/api")
from app.near_chain.onchain import near_onchain
from app.near_chain.contract_ops import call_contract
p = json.load(sys.stdin)
print(json.dumps(asyncio.run(call_contract(near_onchain, p["contract"], p["method"], p["args"])))[:500])
'''

with sync_playwright() as p:
    R.check("setup", "the emulator starts from the factory state", reset_board().get("state") == "unpaired")
    token = mint(ME)
    browser, ctx, page = open_desk(p, ME, token)

    # our wallet, as the page sees it: window.near.signMessage -> signs NEP-413 with our key
    def wallet_sign(params):
        sig = w.priv.sign(nep413_digest(params["message"], bytes(params["nonce"]), params["recipient"]))
        return {"signature": base64.b64encode(sig).decode(), "publicKey": w.pub, "accountId": ME}
    page.expose_function("__walletSign", wallet_sign)
    page.add_init_script("window.near = { isTest: true, signMessage: (p) => window.__walletSign(p) };")
    page.reload()

    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(3000)
    R.check("gate", "no board on chain for this wallet yet: the desk is locked (real chain read, no stub)", "0 boards in your registry" in text(page))

    # ---------------------------------------------------------------- the wizard, for real
    page.get_by_role("button", name=re.compile("PAIR A BOARD", re.I)).first.click()
    dlg = page.get_by_role("dialog")
    dlg.get_by_text("ONLINE", exact=False).first.wait_for(timeout=15000)
    dlg.locator("input").first.fill(api(BOARD, "GET", "/v1/health", token)[1]["board_id"])
    dlg.get_by_role("button", name="Proceed").click(); dlg.get_by_text("02 / 03").wait_for(timeout=10000)
    dlg.get_by_role("button", name="Proceed").click(); dlg.get_by_text("03 / 03").wait_for(timeout=60000)
    dlg.get_by_role("button", name=re.compile("Activate Station", re.I)).click()
    page.wait_for_timeout(1500)
    for _ in range(40):     # the transaction takes a few seconds on testnet
        if not dlg.count() or "Pairing Node" not in dlg.inner_text():
            break
        page.wait_for_timeout(1500)
    body = text(page)
    shot(page, "identity_after_activate")
    R.check("wizard", "Activate Station signs with the wallet and registers the board on chain (no error shown)", "nearblocks" in body.lower() or not dlg.count() or "error" not in dlg.inner_text().lower(), (dlg.inner_text()[-160:] if dlg.count() else "wizard closed on success"))

    time.sleep(4)
    entries = chain_view(REGISTRY, "registrations_for", {"owner": ME})
    board_id = api(BOARD, "GET", "/v1/health", token)[1]["board_id"]
    board_account = api(CLOUD, "GET", "/v1/relay/near/agent/did", token)[1]["id"].split(":")[-1]
    mine = [e for e in entries if e["board_account"] == board_account]
    R.check("chain", "the registry contract holds this wallet's board", len(mine) == 1 and mine[0]["active"])
    v = independent_verify(mine[0], ME) if mine else {}
    R.check("chain", "independent verification: board signed, wallet signed, key is the owner's, identity consistent", bool(v) and all(v.values()), str(v))

    # ---------------------------------------------------------------- the desk unlocks from the chain alone
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(4000)
    R.check("gate", "the desk unlocks because the CHAIN lists the board (no stub)", "0 boards in your registry" not in text(page) and "Nova" in text(page) or "RAM" in text(page), text(page)[:90])
    page.locator('aside button[title="Fleet"]').first.click(); page.wait_for_timeout(1800)
    R.check("fleet", "the fleet shows the on-chain board with a verified declaration", board_id in text(page) and "1 board" in text(page))
    shot(page, "identity_fleet")

    # ---------------------------------------------------------------- DID card
    page.locator('aside button[title="NEAR Hub"]').first.click(); page.wait_for_timeout(1500)
    page.get_by_role("button", name="W3C DID Identity").click(); page.wait_for_timeout(5000)
    card = text(page)
    shot(page, "identity_did_card")
    R.check("did-ui", "the card shows the board's own DID (not the station's)", re.search(r"did:near:[0-9a-f]{64}", card) is not None and "neardesk-op-7708" not in re.split("board did", card, flags=re.I)[1][:120])
    R.check("did-ui", "…its owner wallet is this wallet", ME in card)
    R.check("did-ui", "…and says ANCHORED on NEAR with the checks that were verified", "anchored on near" in card.lower() and "board signature valid" in card.lower() and "owner signature valid" in card.lower(), (re.search(r"anchored on near \(block \d+\)", card, re.I) or re.search(r".{0,80}$", card)).group(0))

    # ---------------------------------------------------------------- ATTACKS on the registry
    station = api(BOARD, "GET", "/v1/near/account", token)[1]["account_id"]
    # 1. impersonation of an implicit account: now refused by the contract itself
    att_board, att_wallet = Wallet(), Wallet()
    res = container_call(REGISTRY, "register", forge_registration(att_board, att_wallet, ME, station, "AttackerBoard00001", int(time.time())))
    R.check("attack", "registering a board under OUR account with their own wallet key is refused ON CHAIN", res.get("ok") is False and "not the key of this implicit account" in json.dumps(res), str(res.get("error"))[:100])
    # 2. a NAMED account cannot be checked by a contract: the contract accepts, the reader must not
    victim = "neardesk-op-7708.testnet"
    res = container_call(REGISTRY, "register", forge_registration(att_board, att_wallet, victim, station, "AttackerBoard00002", int(time.time())))
    time.sleep(4)
    listed = chain_view(REGISTRY, "registrations_for", {"owner": victim})
    R.check("attack", "under a NAMED account the contract cannot tell (it stores the attacker's entry)", any(e["board_account"] == att_board.account for e in listed), f"{len(listed)} entries on chain for {victim}")
    s, reg = api(WEB, "GET", "/v1/registry", mint(victim, True))
    R.check("attack", "…but the desk's reader checks the key against the account's keys on chain and ignores it", att_board.account not in json.dumps(reg), f"boards listed for {victim}: {[b['board_id'] for b in reg.get('boards', [])]}")
    container_call(REGISTRY, "deactivate", {"board_account": att_board.account})
    # 3. our own board is untouched through all of this
    s, reg = api(WEB, "GET", "/v1/registry", mint(ME, True))
    R.check("attack", "OUR board is still the only one listed for our account", [b["board_id"] for b in reg.get("boards", [])] == [board_id], str([b["board_id"] for b in reg.get("boards", [])]))
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(3500)
    page.locator('aside button[title="Fleet"]').first.click(); page.wait_for_timeout(1800)
    R.check("attack", "the Fleet screen shows only our board", "AttackerBoard" not in text(page) and board_id in text(page))

    browser.close()

reset_board()
sys.exit(0 if R.summary() else 1)
