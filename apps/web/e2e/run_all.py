"""Run every desk check in order and leave the emulator unpaired. Usage: python run_all.py"""
import subprocess
import sys
import time

from harness import *

PY = sys.executable
steps = []


def run(name, script):
    print(f"\n==================== {name} ====================", flush=True)
    r = subprocess.run([PY, script], env={**os.environ, "PYTHONIOENCODING": "utf8"})
    steps.append((name, r.returncode == 0))


run("Guard: a board owned by someone else cannot be taken", "flow_guard.py")
run("UI flows (onboarding, chat, approvals, terminal, files, NEAR hub, budget, library, P2P, remote-only)", "flow_ui.py")

run("Agent tools: files, code-then-run, diffs, browser, swap gate, wallet limits", "flow_agent_tools.py")
run("Jobs: real processes, services, checks, recipes, research, file operations", "flow_jobs.py")
run("Truth: MPC addresses, anchored audit, key report, verified payments", "flow_truth.py")
run("Identity: board DID bound to a wallet, registered on testnet, verified from the chain", "e2e_identity.py")
run("Identity in the real UI: injected wallet signs, desk unlocks from the chain, attacks ignored", "flow_identity_ui.py")

# the capability sweep needs a paired, online board: pair one the way the wizard does, then reset
acct = new_account("sweep")
reset_board()
code = api(BOARD, "POST", "/v1/setup/cloud/pair", mint(acct))[1]["code"]
api(CLOUD, "POST", "/v1/pair/claim", mint(acct), {"code": code})
for _ in range(25):
    if api(BOARD, "GET", "/v1/setup/cloud", mint(acct))[1].get("state") == "online":
        break
    time.sleep(1.5)
run("API capability sweep (through web -> cloud -> relay -> board)", "sweep_api.py")
reset_board()

print("\n==================== SUMMARY ====================")
for name, ok in steps:
    print(("PASS  " if ok else "FAIL  ") + name)
sys.exit(0 if all(ok for _, ok in steps) else 1)
