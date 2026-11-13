"""
The whole identity flow in the real UI, with a wallet that is ours injected in the browser (it answers
signMessage the way Meteor would), against NEAR testnet and the real registry contract. No chain stub.
"""
import subprocess
import sys

from harness import *
from chainkit import Wallet, chain_view, independent_verify, nep413_digest

REGISTRY = "registry.neardesk-op-7708.testnet"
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
    mine = [e for e in entries if e["board_id"] == board_id]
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

    # ---------------------------------------------------------------- ATTACK: someone registers THEIR board under OUR account
    att_board, att_wallet = Wallet(), Wallet()
    station = api(BOARD, "GET", "/v1/near/account", token)[1]["account_id"]
    nonce = os.urandom(32)
    decl = {"kind": "neardesk.hardware.declaration.v1", "board_id": "AttackerBoard00001", "owner": ME, "board_pubkey": att_board.pub, "board_account": att_board.account,
            "board_did": "did:near:" + att_board.account, "station": station, "hardware_type": "fake", "endpoint": "x", "network": "testnet",
            "issued_at": int(time.time()), "operator_nonce": nonce.hex(), "operator_recipient": REGISTRY}
    text_decl = json.dumps(decl, sort_keys=True, separators=(",", ":"))
    args = {"declaration": text_decl, "station_signature": att_board.priv.sign(text_decl.encode()).hex(), "station_pubkey": att_board.pub,
            "operator_signature": att_wallet.priv.sign(nep413_digest(text_decl, nonce, REGISTRY)).hex(), "operator_pubkey": att_wallet.pub,
            "operator_nonce": nonce.hex(), "operator_recipient": REGISTRY}
    out = container_py(CALL, {"contract": REGISTRY, "method": "register", "args": args})
    time.sleep(4)
    on_chain = chain_view(REGISTRY, "registrations_for", {"owner": ME})
    R.check("attack", "the contract DOES accept the attacker's registration under our account (it cannot tell)", any(e["board_id"] == "AttackerBoard00001" for e in on_chain), f"{len(on_chain)} entries on chain: {out[:90]}")
    s, reg = api(WEB, "GET", "/v1/registry", mint(ME, True))
    boards = [b["board_id"] for b in reg.get("boards", [])]
    R.check("attack", "…but the desk's reader ignores it: only OUR board is listed", boards == [board_id], str(boards))
    goto(page, f"{WEB}/dashboard"); page.wait_for_timeout(3500)
    page.locator('aside button[title="Fleet"]').first.click(); page.wait_for_timeout(1800)
    R.check("attack", "the Fleet screen does not show the attacker's board", "AttackerBoard00001" not in text(page) and board_id in text(page))

    # clean up the attacker's entry (the station that sent it may deactivate it)
    container_py(CALL, {"contract": REGISTRY, "method": "deactivate", "args": {"board_id": "AttackerBoard00001"}})
    browser.close()

reset_board()
sys.exit(0 if R.summary() else 1)
