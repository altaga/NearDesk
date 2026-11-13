"""
Capability sweep: does each thing NearDesk promises actually work, through the real path
(web proxy -> cloud relay -> board)? Needs the emulator paired to some account (run onboarding first).
"""
import re
import sys
import time

from harness import *

R = Results()
st = api(BOARD, "GET", "/v1/setup/cloud", mint("probe.testnet"))[1]
OWNER = st.get("owner_account")
if not st.get("linked") or st.get("state") != "online":
    raise SystemExit("The emulator must be paired and online. Run onboarding first. status=" + json.dumps(st))
tok = mint(OWNER, owner=True)
print("operator:", OWNER, "\n")


def call(method, path, body=None, token=None, timeout=90):
    return api(WEB, method, path, token or tok, body, timeout)


def has(d, *keys):
    return all(k in d for k in keys)


# ------------------------------------------------------------------ board & telemetry
s, b = call("GET", "/v1/telemetry")
R.check("board", "live telemetry (cpu/ram/gpu/temp)", s == 200 and has(b, "cpu_percent", "memory", "gpu"), f"{s} cpu={b.get('cpu_percent')} temp={b.get('gpu', {}).get('temperature_c')}")
s, b = call("GET", "/v1/board/info")
R.check("board", "board identity", s == 200 and "Jetson" in json.dumps(b), f"{s} {str(b)[:80]}")
s, b = call("GET", "/v1/board/processes")
R.check("board", "process list", s == 200 and isinstance(b, (list, dict)) and len(b) > 0, f"{s} n={len(b) if hasattr(b, '__len__') else '?'}")

# ------------------------------------------------------------------ NEAR: chain signatures, intents, fencing, audit, DID, economy
for chain in ("ethereum", "solana", "bitcoin", "base"):
    s, b = call("POST", "/v1/near/derive", {"chain": chain, "derivation_path": "1"})
    R.check("chain-signatures", f"derive {chain} address", s == 200 and len(str(b.get("derived_address", ""))) > 20, f"{s} {str(b.get('derived_address'))[:42]}")
s, b = call("POST", "/v1/near/intents/quote", {"asset_in": "SOL", "asset_out": "NEAR", "amount_in": "1"})
R.check("intents", "real 1Click quote", s == 200 and b.get("amount_out") and b.get("quote_id"), f"{s} out={b.get('amount_out')} id={str(b.get('quote_id'))[:10]}")
s, b = call("GET", "/v1/near/fencing")
R.check("fencing", "scoped-key fencing status", s == 200, f"{s} {str(b)[:100]}")
s, b = call("GET", "/v1/near/attestation")
R.check("tee", "TEE attestation report", s == 200 and "verified" in b, f"{s} verified={b.get('verified')} {str(b.get('error') or b.get('message') or '')[:80]}")
s, b = call("GET", "/v1/near/agent/did")
R.check("did", "W3C DID document", s == 200 and (b.get("id", "").startswith("did:")), f"{s} {str(b.get('id'))[:60]}")
s, b = call("GET", "/v1/near/agent/credential")
R.check("did", "verifiable credential (Ed25519)", s == 200 and has(b, "proof"), f"{s}")
s, b = call("GET", "/v1/near/agent/economy")
R.check("economy", "agent economy ledger", s == 200, f"{s} {str(b)[:100]}")
s, b = call("POST", "/v1/near/agent/task", {"client_agent": "peer-agent.testnet", "service_type": "mpc_address_derivation", "payment_tx_hash": "11111111111111111111111111111111111111111111", "params": {}})
R.check("economy", "a service is refused without a real on-chain payment (see flow_truth for the paid path)", s == 402, f"{s} {str(b)[:100]}")
s, b = call("GET", "/v1/near/audit")
R.check("audit", "on-chain audit trail endpoint", s == 200, f"{s} {str(b)[:100]}")

# ------------------------------------------------------------------ approvals gate + remote shell
s, b = call("POST", "/v1/board/terminal", {"command": "uname -a && whoami"})
appr = b.get("approval_id")
R.check("approval-gate", "a shell command is held for operator approval", s == 200 and b.get("requires_approval") is True and appr, f"{s} id={appr}")
s, pend = call("GET", "/v1/approvals")
ids = [a.get("id") for a in (pend if isinstance(pend, list) else pend.get("pending", []))]
R.check("approval-gate", "it appears in the pending queue and was NOT executed yet", appr in ids)
s, b = call("POST", f"/v1/approvals/{appr}/resolve", {"approved": True, "resolved_by": OWNER})
xr = (b.get("payload") or {}).get("execution_result") or {}
R.check("remote-shell", "approved command really runs on the board (real output, exit 0)", s == 200 and xr.get("exit_code") == 0 and "Linux jetson" in xr.get("output", ""), f"{xr.get('output', '')[:90]!r}")
anchored = None
for _ in range(15):
    anchored = next((a for a in call("GET", "/v1/near/audit")[1] if a.get("id") == (b.get("id") or "")), None)
    if anchored and anchored.get("status") != "pending":
        break
    time.sleep(3)
R.check("audit", "…and the approval is anchored on NEAR testnet with a real transaction", bool(anchored) and anchored.get("status") == "anchored" and bool(anchored.get("tx_hash")), f"{anchored and anchored.get('status')} {anchored and (anchored.get('tx_hash') or anchored.get('reason'))}")
s, b = call("POST", "/v1/board/terminal", {"command": "echo SHOULD_NOT_RUN > /tmp/rejected.txt"})
rid = b.get("approval_id")
call("POST", f"/v1/approvals/{rid}/resolve", {"approved": False, "resolved_by": OWNER})
s, b = call("POST", "/v1/board/terminal", {"command": "test -f /tmp/rejected.txt && echo EXISTS || echo ABSENT"})
a2 = b.get("approval_id")
s, b = call("POST", f"/v1/approvals/{a2}/resolve", {"approved": True, "resolved_by": OWNER})
R.check("approval-gate", "a rejected command never runs", "ABSENT" in ((b.get("payload") or {}).get("execution_result") or {}).get("output", ""), str((b.get("payload") or {}).get("execution_result")))
s, b = call("POST", "/v1/board/terminal", {"command": "rm -rf /"})
rm_id = b.get("approval_id")
s, b = call("POST", f"/v1/approvals/{rm_id}/resolve", {"approved": True, "resolved_by": OWNER}) if rm_id else (0, {})
xr = (b.get("payload") or {}).get("execution_result") or {}
R.check("guardrails", "destructive commands are refused by RULE (not only by the human approving)", xr.get("exit_code") is None and "blocked" in json.dumps(b).lower(), f"approved rm -rf / ran: exit={xr.get('exit_code')} {xr.get('output', '')[:70]!r}")

# ------------------------------------------------------------------ files
s, b = call("POST", "/v1/edge/files/write", {"path": "e2e/hello.txt", "content": "hello from the desk"})
R.check("files", "write a file on the board", s == 200, f"{s} {str(b)[:100]}")
s, b = call("GET", "/v1/edge/files?path=e2e")
R.check("files", "list it", s == 200 and "hello.txt" in json.dumps(b), f"{s}")
s, b = call("GET", "/v1/edge/files/read?path=e2e/hello.txt")
R.check("files", "read it back", s == 200 and "hello from the desk" in json.dumps(b), f"{s}")
s, b = call("GET", "/v1/edge/files/read?path=../../etc/passwd")
R.check("files", "path traversal outside the workspace is refused", s >= 400 or "root:" not in json.dumps(b), f"{s} {json.dumps(b)[:100]}")

# ------------------------------------------------------------------ jobs
s, b = call("POST", "/v1/jobs/enqueue", {"name": "e2e-job", "kind": "service", "command": "sleep 120"})
R.check("jobs", "a background job waits for the operator's approval", s == 200 and b.get("requires_approval"), f"{s} {str(b)[:100]}")
s, r = call("POST", f"/v1/approvals/{b.get('approval_id')}/resolve", {"approved": True, "resolved_by": OWNER})
jid = ((r.get("payload") or {}).get("execution_result") or {}).get("job_id")
R.check("jobs", "approved: it runs as a real process", bool(jid), f"{s}")
time.sleep(2)
s, b = call("GET", "/v1/jobs")
R.check("jobs", "job appears with its real status", s == 200 and any(j["id"] == jid and j["status"] == "running" for j in b.get("jobs", [])), f"{s}")
if jid:
    s, b = call("POST", f"/v1/jobs/{jid}/cancel")
    R.check("jobs", "cancel a job", s == 200, f"{s}")

# ------------------------------------------------------------------ memory, vault, experts
s, b = call("POST", "/v1/memory", {"content": "E2E memory: the operator prefers concise answers."})
R.check("memory", "save sovereign memory", s == 200, f"{s}")
s, b = call("GET", "/v1/memory")
R.check("memory", "read it back", s == 200 and "E2E memory" in json.dumps(b), f"{s}")
s, b = call("POST", "/v1/vault", {"name": "E2E_VAULT_TOKEN", "value": "supersecretvalue-12345"})
R.check("vault", "store an encrypted secret", s in (200, 201), f"{s} {str(b)[:80]}")
s, b = call("GET", "/v1/vault")
listing = json.dumps(b)
R.check("vault", "listing never reveals the value", "supersecretvalue-12345" not in listing and "E2E_VAULT_TOKEN" in listing, listing[:140])
s, b = call("POST", "/v1/board/terminal", {"command": "echo token=$E2E_VAULT_TOKEN"})
vid = b.get("approval_id")
s, b = call("POST", f"/v1/approvals/{vid}/resolve", {"approved": True, "resolved_by": OWNER})
xo = ((b.get("payload") or {}).get("execution_result") or {}).get("output", "")
R.check("vault", "secret is injected into the subprocess but redacted from its output", "supersecretvalue-12345" not in xo and "token=" in xo and xo.strip() != "token=", repr(xo))
s, b = call("GET", "/v1/brains")
R.check("experts", "expert personas available", s == 200 and any("Security" in x.get("name", "") for x in b), f"{s} {[x.get('name') for x in b][:5]}")

# ------------------------------------------------------------------ headless browser runtime
s, b = call("GET", "/v1/browser/status")
R.check("browser", "browser runtime status", s == 200, f"{s} {str(b)[:100]}")
s, b = call("POST", "/v1/browser/action", {"action": "open", "url": "https://example.com"}, timeout=120)
R.check("browser", "open a page in the board's headless Chromium", s == 200 and "error" not in json.dumps(b).lower()[:200], f"{s} {str(b)[:160]}")

# ------------------------------------------------------------------ AI chat through cloud -> relay -> board -> gateway
for tier in ("light", "smart", "heavy"):
    s, b = call("POST", "/v1/chat", {"messages": [{"role": "user", "content": "Reply with the single word: ok"}], "tier": tier})
    R.check("chat", f"{tier} tier answers", s == 200 and b.get("ok") is True and b.get("tier") == tier, f"{s} model={b.get('model')} fb={b.get('fallback_from')}")
tools_seen = {}
for label, prompt, tool in [
    ("telemetry", "Show me the board hardware telemetry", "get_board_metrics"),
    ("derive", "Derive my Ethereum and Solana addresses", "near_derive_address"),
    ("quote", "Quote 2.5 SOL to NEAR via 1Click", "near_intent_quote"),
    ("attestation", "Verify the TEE hardware attestation", "near_tee_attestation"),
    ("budget", "Inspect the NEAR AI budget status", "near_budget_status"),
    ("shell", "Run `uname -a` on the board", "execute_command"),
]:
    s, b = call("POST", "/v1/chat", {"messages": [{"role": "user", "content": prompt}], "tier": "light"})
    used = [t["tool"] for t in b.get("tool_executions", [])]
    out = b.get("tool_executions", [{}])[0].get("output") if used else None
    ok_tool = tool in used
    detail = f"{s} tools={used} {str(out)[:90]}"
    if label == "budget" and ok_tool:
        ok_tool = isinstance(out, dict) and not out.get("error") and not out.get("ok") is False
    R.check("agent-tools", f"agent uses {tool} for '{label}'", ok_tool, detail)
s, b = call("POST", "/v1/chat", {"messages": [{"role": "user", "content": "@SecurityAuditor audit this board's exposure in 3 bullets"}], "tier": "light"})
R.check("experts", "@SecurityAuditor persona answers (non-empty, uses its angle)", s == 200 and b.get("ok") and len(b.get("content", "").strip()) > 80, f"steps={b.get('agent_steps')} {b.get('content', '')[:110]!r}")

# ------------------------------------------------------------------ the agent loop: tools AND an answer
s, b = call("POST", "/v1/chat", {"messages": [{"role": "user", "content": "What is the GPU temperature of the board right now? Answer in one sentence with the number."}], "tier": "light"})
ans = b.get("content", "")
real_temp = call("GET", "/v1/telemetry")[1].get("gpu", {}).get("temperature_c")
ok_ans = (bool(re.search(r"\d", ans)) if real_temp is not None else bool(re.search(r"not available|unavailable|no (temperature )?(reading|sensor)|n/a|cannot|can't|unable", ans, re.I)) and "41.5" not in ans)
R.check("agent-loop", "the agent reads its tool result and reports the real value (or that there is none)", ok_ans, f"reading={real_temp} {ans[:100]!r}")
s, b = call("POST", "/v1/chat", {"messages": [{"role": "user", "content": "Run `date` on the board and tell me the result"}], "tier": "light"})
R.check("agent-loop", "a command the agent proposes STOPS at the approval gate", b.get("stopped_for") == "awaiting_approval" and "approval" in b.get("content", "").lower(), f"stopped_for={b.get('stopped_for')} {b.get('content', '')[:110]!r}")
pend = [a for a in call("GET", "/v1/approvals")[1] if "date" in json.dumps(a.get("payload", {}))]
if pend:
    s, r = call("POST", f"/v1/approvals/{pend[0]['id']}/resolve", {"approved": True, "resolved_by": OWNER})
    R.check("agent-loop", "approving it runs it on the board", ((r.get("payload") or {}).get("execution_result") or {}).get("exit_code") == 0, str((r.get("payload") or {}).get("execution_result"))[:100])

# ------------------------------------------------------------------ cloud-side: budget + isolation
s, b = call("GET", "/v1/budget/me")
R.check("ai-budget", "owner sees own usage in the cloud ledger", s == 200 and b.get("unmetered") is True and b.get("calls", 0) > 0, f"{s} calls={b.get('calls')} spent={b.get('spent_usd')}")
other = f"guest-{secrets.token_hex(3)}.testnet"
s, b = call("PUT", f"/v1/budget/accounts/{other}", {"allocated_usd": 0.05})
R.check("ai-budget", "owner funds another account", s == 200 and b.get("allocated_usd") == 0.05, f"{s}")
s, b = call("GET", "/v1/health", token=mint(other))
R.check("remote", "that other account still cannot reach the owner's board", s == 404, f"{s}")
s, b = call("POST", "/v1/chat", {"messages": [{"role": "user", "content": "hi"}]}, token=mint(other))
R.check("remote", "…and cannot chat through it either (no board for it)", s == 404, f"{s}")

sys.exit(0 if R.summary() else 1)
