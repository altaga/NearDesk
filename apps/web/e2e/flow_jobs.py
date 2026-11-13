"""
Real background jobs on the board: supervised processes, logs, services, verification, deploy recipes, research.
Talks to the emulator directly. Everything that runs a command waits for the operator's approval first.
"""
import sys
import time

from harness import *

R = Results()
OWNER = "a69d770c221f3f4b9ed0dc913a201940a355deeceb112a55b340a5cf30ee1ed6"
tok = mint(OWNER, owner=True)
A = lambda m, p, b=None, t=90: api(BOARD, m, p, tok, b, timeout=t)


def approve(approval_id):
    s, r = A("POST", f"/v1/approvals/{approval_id}/resolve", {"approved": True})
    return (r.get("payload") or {}).get("execution_result") or {}


def job(job_id):
    return next((j for j in A("GET", "/v1/jobs")[1]["jobs"] if j["id"] == job_id), None)


def wait_status(job_id, want, secs=30):
    end = time.time() + secs
    while time.time() < end:
        j = job(job_id)
        if j and j["status"] in want:
            return j
        time.sleep(1)
    return job(job_id)


# no invented daemons
jobs0 = A("GET", "/v1/jobs")[1]["jobs"]
R.check("jobs", "no made-up system daemons are listed", not any("Tegrastats" in j["name"] or "Solver Watcher" in j["name"] for j in jobs0), f"{len(jobs0)} job(s)")

TICK = "ticker-" + secrets.token_hex(3)
# a job waits for approval, then really runs
s, b = A("POST", "/v1/jobs/enqueue", {"name": TICK, "kind": "task", "command": "for i in 1 2 3; do echo tick-$i; sleep 1; done; exit 0"})
R.check("jobs", "enqueue holds the command for approval (nothing runs yet)", b.get("requires_approval") and not any(j["name"] == TICK for j in A("GET", "/v1/jobs")[1]["jobs"]), str(b)[:70])
ex = approve(b["approval_id"])
R.check("jobs", "approved: the job starts as a real process", ex.get("status") == "started" and ex.get("job_id"), ex.get("output", ""))
j = wait_status(ex["job_id"], ("completed", "failed"))
logs = A("GET", f"/v1/jobs/{ex['job_id']}/logs")[1].get("logs", "")
R.check("jobs", "it completes with exit code 0 and its real output in the log", j and j["status"] == "completed" and j.get("exit_code") == 0 and "tick-3" in logs, f"{j and j['status']} {logs.strip()[-30:]!r}")

# a failing job is reported as failed, not as running
s, b = A("POST", "/v1/jobs/enqueue", {"name": "boom", "kind": "task", "command": "echo about to fail; exit 7"})
ex = approve(b["approval_id"])
j = wait_status(ex["job_id"], ("completed", "failed"))
R.check("jobs", "a failing job shows failed with its real exit code", j and j["status"] == "failed" and j.get("exit_code") == 7, f"{j and j['status']} {j and j.get('exit_code')}")

# a service: stays running, can be stopped, takes its children with it
s, b = A("POST", "/v1/jobs/enqueue", {"name": "web", "kind": "service", "command": "python3 -m http.server 8099 --directory /home/jetson/workspace", "port": 8099})
ex = approve(b["approval_id"])
time.sleep(2)
j = job(ex["job_id"])
R.check("services", "a service keeps running after the request that started it", j and j["status"] == "running" and j.get("pid"), f"{j and j['status']} pid={j and j.get('pid')}")
alive = container_alive = None
s, svc = A("POST", "/v1/jobs/enqueue", {"name": "probe", "kind": "task", "command": "python3 -c \"import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8099/').status)\""})
ex2 = approve(svc["approval_id"])
j2 = wait_status(ex2["job_id"], ("completed", "failed"))
R.check("services", "the service really serves HTTP on its port", j2 and "200" in A("GET", f"/v1/jobs/{ex2['job_id']}/logs")[1].get("logs", ""))
s, c = A("POST", f"/v1/jobs/{ex['job_id']}/cancel")
time.sleep(1)
j = job(ex["job_id"])
R.check("services", "stopping it ends the process", j and j["status"] == "stopped", j and j["status"])

# preview of a service page through the board's own route: only ports of running jobs
api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "site/index.html", "content": "<html><head><title>Preview OK</title><link rel=stylesheet href=s.css></head><body><h1>served by a job</h1></body></html>"})
api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "site/s.css", "content": "h1{color:red}"})
for j_ in A("GET", "/v1/jobs")[1]["jobs"]:
    if j_["status"] == "running" and j_.get("port") in (8098, 8099):
        A("POST", f"/v1/jobs/{j_['id']}/cancel")
s_, b_ = A("POST", "/v1/jobs/enqueue", {"name": "site", "kind": "service", "command": "python3 -m http.server 8098 --directory /home/jetson/workspace/site", "port": 8098})
ex_ = approve(b_["approval_id"])
time.sleep(2)
import urllib.request as _u
req = _u.Request(BOARD + "/v1/edge/preview/8098/", headers={"authorization": "Bearer " + tok})
page = _u.urlopen(req, timeout=20).read().decode()
R.check("preview", "a running job's page is served through the board's preview route", "served by a job" in page)
css = _u.urlopen(_u.Request(BOARD + "/v1/edge/preview/8098/s.css", headers={"authorization": "Bearer " + tok}), timeout=20).read().decode()
R.check("preview", "…including its stylesheet", "color:red" in css)
R.check("preview", "the board's own API port is not reachable through it", A("GET", "/v1/edge/preview/8000/v1/health")[0] == 404)
R.check("preview", "a port no job declared is refused", A("GET", "/v1/edge/preview/22/")[0] == 404)
A("POST", f"/v1/jobs/{ex_['job_id']}/cancel")
time.sleep(1)
R.check("preview", "once the job is stopped, the preview is gone", A("GET", "/v1/edge/preview/8098/")[0] == 404)

# policy still applies to jobs
s, b = A("POST", "/v1/jobs/enqueue", {"name": "evil", "kind": "task", "command": "rm -rf /"})
ex = approve(b["approval_id"]) if b.get("approval_id") else {}
R.check("jobs", "a destructive command is refused by policy even when approved", ex.get("blocked") is True or b.get("ok") is False, str(ex or b)[:90])

# verification: runs what the project declares, with real results
api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "chk/test_ok.py", "content": "def test_ok():\n    assert 1 + 1 == 2\n"})
api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": "chk/test_bad.py", "content": "def test_bad():\n    assert 1 + 1 == 3\n"})
plan = A("GET", "/v1/jobs/checks/plan")[1].get("checks", [])
R.check("checks", "the plan lists the test suite the project has", any("pytest" in c["label"] for c in plan), ", ".join(c["label"] for c in plan))
s, b = A("POST", "/v1/jobs/checks", {"repeat": 2})
ex = approve(b["approval_id"])
j = wait_status(ex["job_id"], ("completed", "failed"), 120)
out = A("GET", f"/v1/jobs/{ex['job_id']}/logs?tail=6000")[1].get("logs", "")
R.check("checks", "a failing test makes the check job fail, and the summary says so", j and j["status"] == "failed" and "FAILED" in out and "pytest" in out, f"{j and j['status']}")

# deploy recipe: steps, verify, rollback
recipes = {
    "good": {"steps": ["echo v2 > rec_state.txt"], "verify": "grep -q v2 rec_state.txt", "rollback": ["echo v1 > rec_state.txt"]},
    "bad": {"steps": ["echo broken > rec_state.txt"], "verify": "grep -q v2 rec_state.txt", "rollback": ["echo v1 > rec_state.txt"]},
}
api(BOARD, "POST", "/v1/edge/files/write", tok, {"path": ".desk/recipes.json", "content": json.dumps(recipes)})
names = [r["name"] for r in A("GET", "/v1/jobs/recipes")[1]["recipes"]]
R.check("deploy", "recipes are read from .desk/recipes.json", sorted(names) == ["bad", "good"], str(names))
s, b = A("POST", "/v1/jobs/recipes/good/run")
ex = approve(b["approval_id"])
j = wait_status(ex["job_id"], ("completed", "failed"), 60)
state = api(BOARD, "GET", "/v1/edge/files/read?path=rec_state.txt", tok)[1].get("content", "").strip()
R.check("deploy", "a good recipe applies and verifies", j and j["status"] == "completed" and state == "v2", f"{j and j['status']} state={state}")
s, b = A("POST", "/v1/jobs/recipes/bad/run")
ex = approve(b["approval_id"])
j = wait_status(ex["job_id"], ("completed", "failed"), 60)
state = api(BOARD, "GET", "/v1/edge/files/read?path=rec_state.txt", tok)[1].get("content", "").strip()
R.check("deploy", "a recipe whose verification fails is rolled back and reported failed", j and j["status"] == "failed" and state == "v1" and "rolled back" in A("GET", f"/v1/jobs/{ex['job_id']}/logs")[1].get("logs", ""), f"{j and j['status']} state={state}")

# workspace file operations are confined to the workspace
import base64
b64 = base64.b64encode(b"hello upload").decode()
R.check("files-ops", "mkdir + upload", A("POST", "/v1/edge/files/mkdir", {"path": "ops/dir1"})[0] == 200 and A("POST", "/v1/edge/files/upload", {"path": "ops/dir1/u.txt", "content_base64": b64})[0] == 200)
R.check("files-ops", "the uploaded bytes are on disk", A("GET", "/v1/edge/files/read?path=ops/dir1/u.txt")[1].get("content") == "hello upload")
R.check("files-ops", "upload never replaces an existing file", A("POST", "/v1/edge/files/upload", {"path": "ops/dir1/u.txt", "content_base64": b64})[0] == 422)
R.check("files-ops", "rename within a folder", A("POST", "/v1/edge/files/rename", {"path": "ops/dir1/u.txt", "new_name": "v.txt"})[0] == 200 and A("GET", "/v1/edge/files/read?path=ops/dir1/v.txt")[0] == 200)
R.check("files-ops", "rename cannot move a file out with a path", A("POST", "/v1/edge/files/rename", {"path": "ops/dir1/v.txt", "new_name": "../../x"})[0] == 422)
R.check("files-ops", "delete refuses the workspace root and paths outside it", A("POST", "/v1/edge/files/delete", {"path": "."})[0] == 422 and A("POST", "/v1/edge/files/delete", {"path": "../../etc/hostname"})[0] == 422)
R.check("files-ops", "delete removes a folder recursively", A("POST", "/v1/edge/files/delete", {"path": "ops"})[0] == 200 and A("GET", "/v1/edge/files/read?path=ops/dir1/v.txt")[0] == 404)

# research: a background agent chat that searches, reads and writes a brief
s, r = A("POST", "/v1/jobs/research", {"topic": "How do NVIDIA Jetson Orin Nano power modes differ?"})
R.check("research", "research starts as its own background chat", r.get("ok") and r.get("session_id"), str(r)[:70])
end = time.time() + 240
state = "running"
while time.time() < end and state == "running":
    time.sleep(5)
    state = A("GET", f"/v1/chat/turns/{r['turn_id']}/events")[1].get("state", "running")
full = A("GET", f"/v1/chat/sessions/{r['session_id']}")[1]
tools_used = [t["tool"] for m in full["messages"] for t in (m.get("meta", {}).get("tool_executions") or [])]
R.check("research", "it searched the web and opened sources", "web_search" in tools_used and "browser_open" in tools_used, f"state={state} tools={sorted(set(tools_used))}")
files = [e["name"] for e in api(BOARD, "GET", "/v1/edge/files?path=research", tok)[1].get("entries", [])]
brief = api(BOARD, "GET", f"/v1/edge/files/read?path=research/{files[0]}", tok)[1].get("content", "") if files else ""
R.check("research", "a markdown brief with source URLs was written to research/", bool(files) and "http" in brief and len(brief) > 400, f"{files} {len(brief)} chars")

sys.exit(0 if R.summary() else 1)
