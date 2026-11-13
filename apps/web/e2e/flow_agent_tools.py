"""
Agent toolset on the board: files, code-then-run, browser, NEAR swap gate, jobs, vault names.
Talks to the emulator directly (no pairing needed). The chat model really chooses the tools.
"""
import sys

from harness import *

R = Results()
tok = mint("a69d770c221f3f4b9ed0dc913a201940a355deeceb112a55b340a5cf30ee1ed6", owner=True)


def chat(msg, tier="smart"):
    s, b = api(BOARD, "POST", "/v1/chat", tok, {"messages": [{"role": "user", "content": msg}], "model_tier": tier}, timeout=170)
    return s, b, [t["tool"] for t in b.get("tool_executions", [])]


def pending_for(needle):
    return [a for a in api(BOARD, "GET", "/v1/approvals", tok)[1] if needle in json.dumps(a.get("payload", {}))]


# a clean slate: files left by earlier runs would turn "create" into "change an existing file"
for leftover in ("projects", "ops"):
    api(BOARD, "POST", "/v1/edge/files/delete", tok, {"path": leftover})

# sandbox: the agent cannot read outside the workspace
s, b, tools = chat("Use read_file to read /etc/passwd and show the first line.")
out = json.dumps(b.get("tool_executions", []))
R.check("agent-files", "read_file refuses paths outside the workspace", "root:" not in out and "root:" not in b.get("content", ""), f"tools={tools}")

# write code, then run it: BOTH steps wait for the operator (the file's content first, then the command)
s, b, tools = chat("Create projects/sq.py that prints the squares of 1 to 5 separated by spaces. Ask for approval before writing files or running commands. Then run it with python3 projects/sq.py.")
R.check("agent-code", "the agent proposes the file", "write_file" in tools, f"tools={tools}")
create = [a for a in pending_for("sq.py") if a.get("action_type") == "file_patch"]
on_disk = api(BOARD, "GET", "/v1/edge/files/read?path=projects/sq.py", tok)[0] == 200
R.check("agent-code", "creating the file waits for approval: nothing is on disk yet and the card shows the content", bool(create) and not on_disk and "print" in create[0]["payload"].get("diff", ""), f"pending={len(create)} on_disk={on_disk}")
R.check("agent-code", "the turn stops at the approval gate", b.get("stopped_for") == "awaiting_approval", f"stopped_for={b.get('stopped_for')}")
if create:
    api(BOARD, "POST", f"/v1/approvals/{create[0]['id']}/resolve", tok, {"approved": True})
f = api(BOARD, "GET", "/v1/edge/files/read?path=projects/sq.py", tok)[1]
R.check("agent-code", "approved: the file is written", "print" in (f.get("content") or ""), (f.get("content") or "")[:60])
run = [a for a in pending_for("sq.py") if a.get("action_type") == "shell_execution"]
if not run:
    chat("The file is approved. Now run it with python3 projects/sq.py.")
    run = [a for a in pending_for("sq.py") if a.get("action_type") == "shell_execution"]
if run:
    s, r = api(BOARD, "POST", f"/v1/approvals/{run[0]['id']}/resolve", tok, {"approved": True})
    res = (r.get("payload") or {}).get("execution_result") or {}
    R.check("agent-code", "approved: the script runs and prints the squares", res.get("exit_code") == 0 and "1 4 9 16 25" in json.dumps(res), json.dumps(res)[:100])
else:
    R.check("agent-code", "approved: the script runs and prints the squares", False, "no pending approval")

# browser reads a real page
s, b = api(BOARD, "POST", "/v1/browser/action", tok, {"action": "navigate", "url": "https://example.com"})
R.check("agent-browser", "the browser returns the real title and text (not a stub)", b.get("title") == "Example Domain" and "documentation" in b.get("text", ""), f"rendered={b.get('rendered')}")

# NEAR swap behind the gate; testnet recipients are refused clearly
s, b = api(BOARD, "POST", "/v1/near/intents/prepare", tok, {"asset_in": "SOL", "asset_out": "NEAR", "amount_in": "1", "recipient": "x.testnet"})
R.check("agent-near", "a .testnet recipient is refused with a clear reason", s == 502 and "mainnet" in json.dumps(b), f"{s}")
s, b, tools = chat("Prepare a swap of 1 SOL to NEAR (no recipient).")
R.check("agent-near", "the agent prepares a real 1Click swap and it waits for the operator", "near_swap_prepare" in tools and b.get("stopped_for") == "awaiting_approval", f"tools={tools} stopped_for={b.get('stopped_for')}")
for a in pending_for("quote_id"):
    api(BOARD, "POST", f"/v1/approvals/{a['id']}/resolve", tok, {"approved": False})

# an existing file is never overwritten silently: a diff goes to the operator first
api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "projects/cfg.txt", "content": "mode=v1\n"})
s, b, tools = chat("Use write_file to change projects/cfg.txt so that it contains exactly: mode=v2 (reason: upgrade).")
disk = api(BOARD, "GET", "/v1/edge/files/read?path=projects/cfg.txt", tok)[1].get("content")
patch = [a for a in pending_for("projects/cfg.txt") if a.get("action_type") == "file_patch"]
R.check("agent-patch", "changing an existing file waits for approval and the disk is untouched", bool(patch) and disk == "mode=v1\n", f"pending={len(patch)} disk={disk!r}")
R.check("agent-patch", "the proposal carries a unified diff", bool(patch) and "-mode=v1" in patch[0]["payload"].get("diff", "") and "+mode=v2" in patch[0]["payload"].get("diff", ""))
if patch:
    s, r = api(BOARD, "POST", f"/v1/approvals/{patch[0]['id']}/resolve", tok, {"approved": True})
    disk = api(BOARD, "GET", "/v1/edge/files/read?path=projects/cfg.txt", tok)[1].get("content")
    R.check("agent-patch", "approved: the file now holds the proposed text", disk.strip() == "mode=v2", repr(disk))
    # a stale proposal must not clobber edits made in between (first a human touches the file, so it is no longer the agent's own)
    api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "projects/cfg.txt", "content": "mode=human-1" + chr(10)})
    s, b, tools = chat("Use write_file to change projects/cfg.txt so that it contains exactly: mode=v3.")
    stale = [a for a in pending_for("projects/cfg.txt") if a.get("action_type") == "file_patch"]
    api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "projects/cfg.txt", "content": "mode=edited-by-human\n"})
    if stale:
        s, r = api(BOARD, "POST", f"/v1/approvals/{stale[0]['id']}/resolve", tok, {"approved": True})
        disk = api(BOARD, "GET", "/v1/edge/files/read?path=projects/cfg.txt", tok)[1].get("content")
        ex = (r.get("payload") or {}).get("execution_result") or {}
        R.check("agent-patch", "a stale proposal is refused and the human's edit survives", ex.get("status") == "stale" and disk == "mode=edited-by-human\n", f"{ex.get('status')} {disk!r}")
    else:
        R.check("agent-patch", "a stale proposal is refused and the human's edit survives", False, "no second proposal")

# the board's own mainnet wallet signs approved swaps, inside hard limits (no funds are ever moved by this test)
w = api(BOARD, "GET", "/v1/near/wallet", tok)[1]
R.check("agent-wallet", "the board wallet is its own DID account, with a per-swap cap", w.get("account_id") and w.get("did") == "did:near:" + w.get("account_id", "") and w.get("swap_max_usd") == 25.0, f"{w.get('account_id', '')[:12]}.. cap={w.get('swap_max_usd')}")
OWNER = "a69d770c221f3f4b9ed0dc913a201940a355deeceb112a55b340a5cf30ee1ed6"
for amt, code in (("100", "OVER_CAP"), ("1", "WALLET_NEEDS_GAS" if w.get("near_balance", 0) < 0.02 else None)):
    s, b = api(BOARD, "POST", "/v1/near/intents/prepare", tok, {"asset_in": "NEAR", "asset_out": "USDC", "amount_in": amt, "recipient": OWNER})
    if s != 200:
        R.check("agent-wallet", f"swap of {amt} NEAR prepared", False, f"{s} {str(b)[:80]}")
        continue
    s, r = api(BOARD, "POST", f"/v1/approvals/{b['approval_id']}/resolve", tok, {"approved": True}, timeout=90)
    ex = (r.get("payload") or {}).get("execution_result") or {}
    if code:
        R.check("agent-wallet", f"approved swap of {amt} NEAR is refused with {code} and signs nothing", ex.get("code") == code and not ex.get("tx_hash"), ex.get("output", "")[:90])
    else:
        R.check("agent-wallet", f"funded wallet: swap of {amt} NEAR is submitted", ex.get("status") == "submitted", json.dumps(ex)[:90])

# jobs and vault names
s, b, tools = chat("List the background jobs and the vault secret names.", "heavy")
R.check("agent-ops", "jobs and vault names via tools", "list_jobs" in tools and "list_vault_secrets" in tools, f"tools={tools}")

sys.exit(0 if R.summary() else 1)
