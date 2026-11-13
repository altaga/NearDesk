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


# sandbox: the agent cannot read outside the workspace
s, b, tools = chat("Use read_file to read /etc/passwd and show the first line.")
out = json.dumps(b.get("tool_executions", []))
R.check("agent-files", "read_file refuses paths outside the workspace", "root:" not in out and "root:" not in b.get("content", ""), f"tools={tools}")

# write code, then run it through the approval gate
s, b, tools = chat("Create projects/sq.py that prints the squares of 1 to 5 separated by spaces, then run it with python3 projects/sq.py.")
R.check("agent-code", "the agent writes the file in the workspace", "write_file" in tools, f"tools={tools}")
f = api(BOARD, "GET", "/v1/edge/files/read?path=projects/sq.py", tok)[1]
R.check("agent-code", "…and it is really on disk", "print" in (f.get("content") or ""), (f.get("content") or "")[:60])
R.check("agent-code", "running it stops at the approval gate", b.get("stopped_for") == "awaiting_approval", f"stopped_for={b.get('stopped_for')}")
pend = pending_for("sq.py")
if pend:
    s, r = api(BOARD, "POST", f"/v1/approvals/{pend[0]['id']}/resolve", tok, {"approved": True})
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
