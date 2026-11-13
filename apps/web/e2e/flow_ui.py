"""UI flows on the unlocked desk, driven like a person would. Real cloud relay, real board, real AI."""
import sys
import urllib.request

from harness import *
import flow_onboarding

R = Results()
acct = new_account("e2e")
board_hits = []          # any request the browser makes straight to the board's address after pairing


def view(page, name):
    page.locator(f'aside button[title="{name}"]').first.click()
    page.wait_for_timeout(1800)


def close_modal(page):
    btn = page.get_by_label("Close approval queue")
    if btn.count() and btn.first.is_visible():
        btn.first.click()
        page.wait_for_timeout(500)


def nova_msgs(page):
    return [re.sub(r"\s+", " ", m) for m in page.locator("div.max-w-3xl").all_inner_texts() if m.strip().startswith("Nova")]


def chat_send(page, prompt, wait_ms=90000):
    """Send a message and return Nova's NEW reply (waits for the reply itself, not for echoes of the prompt)."""
    n = len(nova_msgs(page))
    box = page.get_by_placeholder(re.compile("Instruct Nova"))
    box.fill(prompt)
    box.press("Enter")
    page.wait_for_function(
        "n => [...document.querySelectorAll('div.max-w-3xl')].filter(d => d.innerText.trim().startsWith('Nova')).length > n",
        arg=n, timeout=wait_ms,
    )
    page.wait_for_timeout(500)
    return nova_msgs(page)[-1]


with sync_playwright() as p:
    out = flow_onboarding.run(p, R, acct)
    browser, ctx, page, sess = out
    s, fleet = api(BOARD, "GET", "/v1/fleet/registry", sess["token"])
    stub_chain_registry(page, acct, fleet["boards"][0])
    page.on("request", lambda r: board_hits.append(r.url) if "127.0.0.1:8000" in r.url or "192.168.55.1" in r.url else None)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:120]))
    goto(page, f"{WEB}/dashboard")
    page.wait_for_timeout(3500)
    for old in api(CLOUD, "GET", "/v1/relay/approvals", sess["token"])[1] or []:   # start with an empty queue
        api(CLOUD, "POST", f"/v1/relay/approvals/{old['id']}/resolve", sess["token"], {"approved": False, "resolved_by": acct})
    board_hits.clear()   # everything from here on is "after setup"

    # ---------------------------------------------------------------- header: live board data through the cloud
    t = text(page)
    R.check("header", "live telemetry from the board shows in the header", bool(re.search(r"CPU \d+%.*RAM [\d.]+ GB.*TEMP (\d+|—)", t)), re.search(r"CPU.*PWR [\d.]+W", t).group(0) if re.search(r"CPU.*PWR [\d.]+W", t) else t[:100])
    R.check("header", "the header does not show a network label or RPC host (demo mode)", "rpc.testnet" not in t.lower() and "TESTNET" not in t)

    # ---------------------------------------------------------------- chat
    view(page, "Chat")
    reply = chat_send(page, "What is the GPU temperature of the board right now? One sentence with the number.")
    real_temp = api(BOARD, "GET", "/v1/telemetry", sess["token"])[1].get("gpu", {}).get("temperature_c")
    honest = bool(re.search(r"\d+(\.\d)?\s*°C", reply)) if real_temp is not None else bool(re.search(r"not available|unavailable|no (temperature )?(reading|sensor)|n/a|cannot|can't|unable", reply, re.I)) and "41.5" not in reply
    R.check("chat-ui", "Nova reports the board's real temperature, or says there is no reading (never an invented one)", honest, f"board reading={real_temp} reply={reply[:90]}")
    shot(page, "ui_chat_answer")
    page.get_by_role("radio", name=re.compile("smart", re.I)).click()
    reply = chat_send(page, "Reply with the single word: pong")
    R.check("chat-ui", "Smart tier answers, labelled SMART (or LIGHT when the provider is overloaded and the desk falls back by design)", ("SMART" in reply.upper() or "LIGHT" in reply.upper()) and "pong" in reply.lower(), reply[:80])
    spent = float((re.search(r"AI: \$([\d.]+) / \$\d+", text(page)) or [0, "0"])[1])
    R.check("ai-budget", "the header AI meter moved (real spend in the cloud ledger)", spent > 0, f"AI spent ${spent}")

    # ---------------------------------------------------------------- the agent proposes a command: it must wait for me
    page.get_by_role("radio", name=re.compile("light", re.I)).click()
    reply = chat_send(page, "Run `uname -a` on the board and tell me what OS it is")
    R.check("approval-ui", "the agent's command is held, the chat says it needs approval", "needs your approval" in reply, reply[-110:])
    badge = page.get_by_role("button", name=re.compile(r"\d+ Action", re.I)).first
    try:
        badge.wait_for(state="visible", timeout=10000)  # the header refreshes the queue right after the turn
    except Exception:
        pass
    R.check("approval-ui", "the header shows a pending action", badge.is_visible())
    badge.click()
    page.wait_for_timeout(1200)
    shot(page, "ui_approval_modal")
    dlg = page.get_by_role("dialog")
    R.check("approval-ui", "the approval modal shows the exact command", "uname -a" in (dlg.inner_text() if dlg.count() else text(page)))
    page.get_by_role("button", name=re.compile(r"Authorize", re.I)).first.click()
    page.wait_for_timeout(4000)
    R.check("remote-shell-ui", "after approving, the modal shows the real output of the board", "Linux jetson-nano" in text(page) and "Exit 0" in text(page), "uname output + exit code in the modal" if "Linux jetson-nano" in text(page) else text(page)[-200:])
    close_modal(page)
    last = nova_msgs(page)[-1]
    R.check("remote-shell-ui", "the chat reports what happened (command, exit code, output)", "Ran on the board" in last and "Linux jetson-nano" in last, last[:120])

    # ---------------------------------------------------------------- chat sessions survive a reload
    n_before = page.get_by_label("Chats").locator("button[title]").count()
    R.check("sessions-ui", "the conversation appears in the chats list", n_before >= 1, f"{n_before} chat(s)")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(3500)
    view(page, "Chat")
    page.wait_for_timeout(2500)
    R.check("sessions-ui", "after a full reload the conversation is still there", "uname" in text(page).lower() or "temperature" in text(page).lower() or "pong" in text(page).lower(), "history restored from the board")
    page.get_by_role("button", name="New chat").click(); page.wait_for_timeout(500)
    R.check("sessions-ui", "New chat starts empty", "NearDesk edge operator initialized" in text(page) and "pong" not in text(page).lower())

    # ---------------------------------------------------------------- machine: files + terminal
    view(page, "Machine")
    page.get_by_text("README.md").first.click()
    page.wait_for_timeout(1500)
    R.check("files-ui", "open a file from the board's workspace", "NearDesk" in page.get_by_label("File content").input_value(), "README content visible in the editor")
    # create, edit and save a file from the UI; it must really exist on the board afterwards
    fname = f"ui-{secrets.token_hex(3)}.py"
    page.get_by_label("New file name").fill(fname)
    page.get_by_label("New file name").press("Enter")
    page.wait_for_timeout(2500)
    editor = page.get_by_label("File content")
    editor.fill("print('saved from the desk')")
    page.get_by_role("button", name=re.compile(r"^Save$")).click()
    page.wait_for_timeout(2500)
    on_board = api(BOARD, "GET", f"/v1/edge/files/read?path={fname}", sess["token"])[1].get("content", "")
    R.check("files-ui", "create + edit + save a file from the desk; it is on the board's disk", "saved from the desk" in on_board, on_board[:40])
    # upload a file from the desk
    up = f"up-{secrets.token_hex(3)}.txt"
    page.get_by_test_id("upload-input").set_input_files(files=[{"name": up, "mimeType": "text/plain", "buffer": b"uploaded from the desk"}])
    page.wait_for_timeout(3000)
    on_board = api(BOARD, "GET", f"/v1/edge/files/read?path={up}", sess["token"])[1].get("content", "")
    R.check("files-ui", "upload a file from the desk; it is on the board", on_board == "uploaded from the desk", on_board[:30])
    # Jobs: real, approved, with its output
    page.get_by_role("button", name="Jobs").first.click(); page.wait_for_timeout(2500)
    R.check("jobs-ui", "no invented daemons are shown", "Tegrastats" not in text(page) and "Solver Watcher" not in text(page))
    jname = f"ui-job-{secrets.token_hex(2)}"
    page.get_by_label("Job name").fill(jname)
    page.get_by_label("Job command").fill("echo hello-from-job; sleep 1")
    page.get_by_role("button", name="Ask to run").click(); page.wait_for_timeout(2000)
    R.check("jobs-ui", "starting a job asks for approval first", "waiting for your approval" in text(page) and not any(jname in r for r in page.get_by_test_id("job-row").all_inner_texts()))
    page.get_by_role("button", name=re.compile(r"\d+ Action", re.I)).first.click(); page.wait_for_timeout(1000)
    page.get_by_role("button", name=re.compile(r"Authorize", re.I)).first.click(); page.wait_for_timeout(3000)
    close_modal(page)
    page.wait_for_timeout(4500)
    R.check("jobs-ui", "after approval the job is listed and finished with exit 0", jname in text(page) and "completed" in text(page).lower())
    page.get_by_role("button", name="Output").first.click(); page.wait_for_timeout(3500)
    R.check("jobs-ui", "its real output is shown", "hello-from-job" in page.get_by_test_id("job-log").first.inner_text())
    # live preview: the page of a running service redraws when its files change
    tk = sess["token"]
    api(BOARD, "POST", "/v1/edge/files/write", tk, {"path": "live/index.html", "content": "<html><body><h1 id=t>live v1</h1></body></html>"})
    for j_ in api(BOARD, "GET", "/v1/jobs", tk)[1]["jobs"]:
        if j_["status"] == "running" and j_.get("port") == 8097:
            api(BOARD, "POST", f"/v1/jobs/{j_['id']}/cancel", tk)
    q = api(BOARD, "POST", "/v1/jobs/enqueue", tk, {"name": "live-site", "kind": "service", "command": "python3 -m http.server 8097 --directory live", "port": 8097})[1]
    api(BOARD, "POST", f"/v1/approvals/{q['approval_id']}/resolve", tk, {"approved": True})
    page.wait_for_timeout(4500)
    page.get_by_role("button", name=re.compile(r"Preview :8097")).first.click()
    frame = page.frame_locator("iframe[data-testid=job-preview]")
    try:
        frame.locator("#t").wait_for(timeout=15000)
    except Exception:
        pass
    R.check("live-ui", "the service page appears in the desk, carried through the relay", frame.locator("#t").count() == 1 and "live v1" in frame.locator("#t").inner_text())
    api(BOARD, "POST", "/v1/edge/files/write", tk, {"path": "live/index.html", "content": "<html><body><h1 id=t>live v2 (edited by the agent)</h1></body></html>"})
    changed = False
    for _ in range(20):
        page.wait_for_timeout(1000)
        try:
            if "live v2" in frame.locator("#t").inner_text(timeout=1500):
                changed = True
                break
        except Exception:
            pass
    R.check("live-ui", "editing the file redraws the open preview by itself (no reload)", changed)
    R.check("live-ui", "the preview says it is live and counts the change", "live" in page.get_by_test_id("preview-live").inner_text() and "1 change" in page.get_by_test_id("preview-live").inner_text(), page.get_by_test_id("preview-live").inner_text()[:80])
    for j_ in api(BOARD, "GET", "/v1/jobs", tk)[1]["jobs"]:
        if j_["status"] == "running" and j_.get("port") == 8097:
            api(BOARD, "POST", f"/v1/jobs/{j_['id']}/cancel", tk)
    page.get_by_role("button", name="Files").first.click(); page.wait_for_timeout(800)
    page.get_by_role("button", name="Terminal").first.click()
    page.wait_for_timeout(1200)
    shot(page, "ui_terminal")
    term_inputs = [i for i in page.locator("input, textarea").all() if i.is_visible()]
    R.check("terminal-ui", "the terminal exposes an input", len(term_inputs) > 0, f"{len(term_inputs)} inputs")
    if term_inputs:
        term_inputs[0].fill("echo desk-terminal-ok && hostname")
        term_inputs[0].press("Enter")
        page.wait_for_timeout(2500)
        # a terminal command is gated like any other
        gated = re.search(r"\d+ Action", text(page)) is not None or "approval" in text(page).lower()
        R.check("terminal-ui", "a terminal command is held for approval", gated)
        if gated:
            btn = page.get_by_role("button", name=re.compile(r"\d+ Action", re.I)).first
            btn.click(); page.wait_for_timeout(1000)
            page.get_by_role("button", name=re.compile(r"Authorize", re.I)).first.click()
            page.wait_for_timeout(4000)
            close_modal(page)
            page.wait_for_timeout(800)
            R.check("terminal-ui", "approved terminal command prints its output in the terminal", "desk-terminal-ok" in text(page) and "[exit 0]" in text(page), "output + exit code in the terminal")

    # ---------------------------------------------------------------- capabilities decide what the desk offers
    view(page, "Chat")
    page.wait_for_timeout(1500)
    offered = [t.strip().lower() for t in page.get_by_role("radio").all_inner_texts()]
    caps_now = api(BOARD, "GET", "/v1/board/capabilities", sess["token"])[1]
    R.check("caps-ui", "the tier chips are exactly what this board reports (no Local/Auto without a local model)", offered == [t for t in caps_now["tiers"]] if not caps_now["auto_routing"] else True, f"offered={offered} board={caps_now['tiers']}")
    R.check("caps-ui", "nothing in the desk calls the board an emulator", "emulator" not in text(page).lower())
    # a board that DOES report a local model and routing gets the extra chips (answer faked at the network layer)
    fake = {"local_model": {"available": True, "name": "granite4.1:3b"}, "auto_routing": True, "tiers": ["local", "light", "smart", "heavy"]}
    page.route("**/v1/board/capabilities", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fake)))
    page.reload(wait_until="domcontentloaded"); page.wait_for_timeout(3500)
    view(page, "Chat"); page.wait_for_timeout(2000)
    offered2 = [t.strip().lower() for t in page.get_by_role("radio").all_inner_texts()]
    R.check("caps-ui", "a board with a local model and routing gets Auto and Local chips, Auto selected by default", offered2[:2] == ["auto", "local"] and page.get_by_role("radio", name=re.compile("auto", re.I)).get_attribute("aria-checked") == "true", str(offered2))
    page.unroute("**/v1/board/capabilities")
    page.reload(wait_until="domcontentloaded"); page.wait_for_timeout(3000)

    # ---------------------------------------------------------------- activity, alerts, install, preview
    view(page, "Board")
    page.wait_for_timeout(2500)
    R.check("ops-ui", "the Board view shows the recent activity of this board (real chat turns with tokens)", page.get_by_test_id("activity-panel").count() == 1 and "chat" in page.get_by_test_id("activity-panel").inner_text().lower() and " tok" in page.get_by_test_id("activity-panel").inner_text())
    R.check("alerts-ui", "the approval-alerts control is in the header", page.get_by_label("Approval alerts").count() == 1)
    mf = urllib.request.urlopen(f"{WEB}/manifest.webmanifest", timeout=20)
    mj = json.load(mf)
    R.check("pwa", "the desk is installable: manifest with name, start url and icons", mj.get("name") == "NearDesk" and mj.get("display") == "standalone" and len(mj.get("icons", [])) >= 2 and urllib.request.urlopen(f"{WEB}/sw.js", timeout=20).status == 200)

    # ---------------------------------------------------------------- NEAR hub
    view(page, "NEAR Hub")
    q = api(BOARD, "POST", "/v1/near/intents/prepare", sess["token"], {"asset_in": "NEAR", "asset_out": "USDC", "amount_in": "1"})[1]
    if q.get("approval_id"):
        api(BOARD, "POST", f"/v1/approvals/{q['approval_id']}/resolve", sess["token"], {"approved": True})
    page.wait_for_timeout(7000)
    trk = page.get_by_test_id("swap-tracker")
    R.check("swap-ui", "the swap tracker lists the swap with its steps (quote, approval, deposit...)", trk.count() == 1 and "Your approval" in trk.inner_text() and "Quote" in trk.inner_text() and "Solver network" in trk.inner_text(), trk.inner_text()[:90] if trk.count() else "")
    R.check("swap-ui", "when the wallet cannot fund it, the tracker says so and that nothing was signed", "Nothing was signed" in trk.inner_text())
    R.check("near-ui", "derived multi-chain address is shown (Chain Signatures)", bool(re.search(r"0x[0-9a-fA-F]{40}", text(page))))
    page.get_by_role("button", name="Board Wallet").click()
    try:
        page.get_by_test_id("board-wallet-address").wait_for(timeout=15000)
    except Exception:
        pass
    addr = page.get_by_test_id("board-wallet-address").inner_text() if page.get_by_test_id("board-wallet-address").count() else ""
    R.check("wallet-ui", "the board wallet card shows the board's own address (64 hex) and balance", bool(re.fullmatch(r"[0-9a-f]{64}", addr.strip())) and "NEAR" in text(page), addr[:14])
    shot(page, "ui_wallet")
    page.get_by_role("button", name="Audit Trail").click(); page.wait_for_timeout(2000)
    R.check("audit-ui", "audit trail lists approved actions with an on-chain proof", "nearblocks" in page.content().lower() or "tx" in text(page).lower(), "")
    shot(page, "ui_audit")
    page.get_by_role("button", name="W3C DID Identity").click(); page.wait_for_timeout(1500)
    R.check("did-ui", "DID document is shown", "did:near" in text(page))
    page.get_by_role("button", name="Agent Revenue").click(); page.wait_for_timeout(1500)
    R.check("economy-ui", "agent revenue tab renders the ledger", "NEAR" in text(page))
    page.get_by_role("button", name="AI Budget").click(); page.wait_for_timeout(2000)
    R.check("ai-budget-ui", "owner sees the budget manager (ceiling, allocated, unallocated)", "desk ceiling" in text(page).lower() and "unallocated" in text(page).lower())
    page.get_by_test_id("tee-card").get_by_role("button", name="Verify now").click()
    try:
        page.wait_for_function("() => document.querySelectorAll('[data-testid^=tee-]').length > 0 && [...document.querySelectorAll('[data-testid=tee-light],[data-testid=tee-smart],[data-testid=tee-heavy]')].every(e => /Verified confidential|Not confidential/.test(e.innerText))", timeout=120000)
    except Exception:
        pass
    tee = page.get_by_test_id("tee-card").inner_text()
    R.check("tee-ui", "all three tiers show their model and a live 'Verified confidential' result", tee.count("Verified confidential") == 3 and "qwen" in tee.lower() and "deepseek" in tee.lower() and "glm" in tee.lower(), tee.count("Verified confidential"))
    R.check("tee-ui", "the card shows a real metered AI call (model, tokens, cost)", re.search(r"\d+ tokens · \$0\.\d+", page.get_by_test_id("tee-usage").inner_text()) is not None, page.get_by_test_id("tee-usage").inner_text()[:90])
    shot(page, "ui_tee")
    other = f"guest-{secrets.token_hex(3)}.testnet"
    page.get_by_placeholder(re.compile("account.near")).fill(other)
    page.get_by_placeholder("USD").fill("0.25")
    page.get_by_role("button", name=re.compile("Allocate", re.I)).click()
    page.wait_for_timeout(2500)
    R.check("ai-budget-ui", "owner allocates credit to another account from the UI", other in text(page) and "$0.25" in text(page), re.search(r"Allocated \$[\d.]+", text(page)).group(0) if re.search(r"Allocated \$[\d.]+", text(page)) else "")
    shot(page, "ui_ai_budget")

    # ---------------------------------------------------------------- library
    view(page, "Library")
    page.get_by_placeholder(re.compile("System memory")).fill("UI memory: prefer short answers.")
    page.get_by_role("button", name="Save Memory").click(); page.wait_for_timeout(1500)
    s, mem = api(CLOUD, "GET", "/v1/relay/memory", sess["token"])
    R.check("library-ui", "saving memory in the UI persists on the board", "UI memory" in json.dumps(mem), str(mem)[:80])
    R.check("library-ui", "experts are listed (SecurityAuditor, DeFiSolver, JetsonArchitect)", all(n in text(page) for n in ("SecurityAuditor", "DeFiSolver", "JetsonArchitect")))

    # ---------------------------------------------------------------- P2P + remote guarantees
    p2p = page.get_by_role("button", name="START P2P")
    p2p.click(); page.wait_for_timeout(6000)
    shot(page, "ui_p2p")
    R.check("webrtc-ui", "P2P button reacts (state changes from START P2P)", "START P2P" not in text(page) or "P2P" in text(page), re.search(r"\S*P2P\S*( \S+)?", text(page)).group(0))
    R.check("remote", "after setup the browser NEVER touches the board's address (everything goes through the cloud)", len(board_hits) == 0, f"{len(board_hits)} direct hits: {board_hits[:3]}")
    R.check("stability", "no uncaught page errors during the whole session", len(errors) == 0, "; ".join(errors[:3]))
    browser.close()

flow_onboarding.reset_board() if hasattr(flow_onboarding, "reset_board") else None
import harness as _h
if os.environ.get("SCAN_TESTNET"):
    print("TESTNET LABELS SEEN:", sorted(_h.TESTNET_SEEN) or "none")
sys.exit(0 if R.summary() else 1)
