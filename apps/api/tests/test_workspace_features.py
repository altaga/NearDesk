"""Unit tests for the workspace features: chat sessions, file operations, agent file proposals, jobs, recipes, MCP, web-search parsing."""
import asyncio
import os
import tempfile
import time
from pathlib import Path

# Isolate every on-disk store BEFORE the app modules are imported.
_TMP = Path(tempfile.mkdtemp(prefix="neardesk-test-"))
os.environ["DESK_ROOT"] = str(_TMP / "workspace")
(_TMP / "workspace").mkdir()

from app.config import settings  # noqa: E402

settings.DATA_DIR = _TMP / "data"
settings.DATA_DIR.mkdir()

import pytest  # noqa: E402

from app.brains import mcp  # noqa: E402
from app.chat import desk_tools, sessions  # noqa: E402
from app.edge import files  # noqa: E402
from app.guardrails.approval import approval_manager  # noqa: E402
from app.jobs import runner  # noqa: E402
from app.jobs.manager import JobsManager  # noqa: E402
from app.tools import websearch  # noqa: E402

files.DESK_ROOT = Path(os.environ["DESK_ROOT"]).resolve()
runner_root = files.DESK_ROOT


# ------------------------------------------------------------------ web search
def test_websearch_parses_results_and_unwraps_redirects():
    page = (
        '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.nvidia.com%2Fjetson&rut=x">NVIDIA <b>Jetson</b></a>'
        '<a class="result__snippet" href="x">Power modes &amp; clocks</a>'
        '<a class="result__a" href="https://duckduckgo.com/y.js?ad=1">An ad</a>'
    )
    out = websearch.parse_results(page, 5)
    assert out == [{"title": "NVIDIA Jetson", "url": "https://docs.nvidia.com/jetson", "snippet": "Power modes & clocks"}]


# ------------------------------------------------------------------ chat sessions
def test_sessions_are_private_to_their_owner_and_notes_are_capped():
    s = sessions.create("alice.testnet")
    sessions.add_message(s["id"], "user", "hello there")
    sessions.retitle_if_new(s["id"], "hello there")
    assert sessions.get("alice.testnet", s["id"])["title"] == "hello there"
    assert sessions.get("bob.testnet", s["id"]) is None
    assert sessions.delete("bob.testnet", [s["id"]]) == 0
    for i in range(200):
        sessions.append_notes(s["id"], f"note {i} " + "x" * 80)
    notes = sessions.get("alice.testnet", s["id"])["notes"]
    assert len(notes) <= sessions.MAX_NOTES_CHARS and "note 199" in notes and "note 0 " not in notes
    assert sessions.delete("alice.testnet", [s["id"]]) == 1


# ------------------------------------------------------------------ files
def test_file_operations_stay_inside_the_workspace():
    assert files.make_dir("a/b")["ok"]
    assert files.upload_file("a/b/f.txt", b"data")["ok"]
    assert not files.upload_file("a/b/f.txt", b"again")["ok"]            # never replaces
    assert not files.upload_file("../escape.txt", b"x")["ok"]
    assert not files.delete_path(".")["ok"]                               # not the root
    assert not files.delete_path("../../etc/hostname")["ok"]
    assert not files.rename_path("a/b/f.txt", "../out")["ok"]
    assert files.rename_path("a/b/f.txt", "g.txt")["ok"]
    assert files.delete_path("a")["ok"] and not (files.DESK_ROOT / "a").exists()
    sibling = files.DESK_ROOT.parent / (files.DESK_ROOT.name + "-evil")
    try:
        files.resolve_path(str(sibling))  # absolute → always refused
        assert False, "escape path must raise PathEscapeError"
    except files.PathEscapeError:
        pass
    try:
        files.resolve_path("../../etc/passwd")
        assert False, "relative escape must raise PathEscapeError"
    except files.PathEscapeError:
        pass
    assert not files.write_file("../escape-write.txt", "x")["ok"]
    assert not files.write_file(".", "x")["ok"]


# ------------------------------------------------------------------ the agent writes files
def test_agent_file_writes_follow_the_proposal_rules():
    w = desk_tools.propose_or_write
    created = w("notes/new.md", "v1")                                       # a NEW file also waits for the operator
    assert created.get("requires_approval") and not (files.DESK_ROOT / "notes/new.md").exists()
    assert "+v1" in approval_manager.get_by_id(created["request_id"]).payload["diff"]
    approval_manager.resolve(created["request_id"], True, "tester")        # approved: written, and now the agent's own
    assert (files.DESK_ROOT / "notes/new.md").read_text() == "v1"
    assert w("notes/new.md", " more", append=True)["ok"]                    # its own, untouched: keeps writing
    assert (files.DESK_ROOT / "notes/new.md").read_text() == "v1 more"
    (files.DESK_ROOT / "notes/new.md").write_text("edited by a human")
    res = w("notes/new.md", "agent overwrite")                              # a human touched it: proposal only
    assert res.get("requires_approval") and (files.DESK_ROOT / "notes/new.md").read_text() == "edited by a human"
    assert "-edited by a human" in approval_manager.get_by_id(res["request_id"]).payload["diff"]
    (files.DESK_ROOT / "theirs.txt").write_text("not the agent's")
    assert w("theirs.txt", "overwrite").get("requires_approval")            # never an agent file
    approved = approval_manager.resolve(res["request_id"], True, "tester")
    assert approved.payload["execution_result"]["status"] == "written"
    assert not w("..", "x")["ok"]
    assert w("research/brief.md", "x", allow_new=True)["ok"]                # chats the operator started for a job that writes its output


def test_create_proposal_is_stale_if_the_file_appears_meanwhile():
    res = desk_tools.propose_or_write("race.txt", "agent text")
    (files.DESK_ROOT / "race.txt").write_text("someone else")
    out = approval_manager.resolve(res["request_id"], True, "tester")
    assert out.payload["execution_result"]["status"] == "stale"
    assert (files.DESK_ROOT / "race.txt").read_text() == "someone else"


def test_stale_patch_is_refused():
    (files.DESK_ROOT / "s.txt").write_text("one")
    res = desk_tools.propose_or_write("s.txt", "two")
    (files.DESK_ROOT / "s.txt").write_text("changed meanwhile")
    out = approval_manager.resolve(res["request_id"], True, "tester")
    assert out.payload["execution_result"]["status"] == "stale"
    assert (files.DESK_ROOT / "s.txt").read_text() == "changed meanwhile"


# ------------------------------------------------------------------ jobs
def _wait(mgr, jid, states, secs=15):
    end = time.time() + secs
    while time.time() < end:
        j = mgr.get(jid)
        if j["status"] in states:
            return j
        time.sleep(0.2)
    return mgr.get(jid)


def test_jobs_report_real_status_exit_code_and_output():
    mgr = JobsManager()
    ok = mgr.start("ok", "task", "echo out-line; exit 0")
    bad = mgr.start("bad", "task", "echo oops >&2; exit 5")
    assert _wait(mgr, ok["id"], ("completed", "failed"))["status"] == "completed"
    j = _wait(mgr, bad["id"], ("completed", "failed"))
    assert j["status"] == "failed" and j["exit_code"] == 5
    assert "out-line" in mgr.logs(ok["id"]) and "oops" in mgr.logs(bad["id"])


def test_service_can_be_stopped_with_its_children():
    mgr = JobsManager()
    job = mgr.start("svc", "service", "sleep 300 & sleep 300")
    time.sleep(0.5)
    assert mgr.get(job["id"])["status"] == "running"
    assert mgr.cancel_job(job["id"]) and mgr.get(job["id"])["status"] == "stopped"


def test_jobs_survive_a_restart_as_lost_not_running():
    mgr = JobsManager()
    job = mgr.start("svc2", "service", "sleep 300")
    mgr.jobs[job["id"]]["pid"] = 999999      # pretend its process is gone, then "restart"
    mgr._save()
    again = JobsManager()
    assert again.get(job["id"])["status"] == "lost"
    mgr.cancel_job(job["id"])


# ------------------------------------------------------------------ recipes and checks
def test_recipe_verifies_and_rolls_back(monkeypatch):
    monkeypatch.setattr(runner, "_root", lambda: files.DESK_ROOT)
    (files.DESK_ROOT / ".desk").mkdir(exist_ok=True)
    import json
    (files.DESK_ROOT / ".desk" / "recipes.json").write_text(json.dumps({
        "good": {"steps": ["echo v2 > st.txt"], "verify": "grep -q v2 st.txt", "rollback": ["echo v1 > st.txt"]},
        "bad": {"steps": ["echo no > st.txt"], "verify": "grep -q v2 st.txt", "rollback": ["echo v1 > st.txt"]},
        "norollback": {"steps": ["false"]},
    }))
    assert runner.run_recipe("good") == 0 and (files.DESK_ROOT / "st.txt").read_text().strip() == "v2"
    assert runner.run_recipe("bad") == 3 and (files.DESK_ROOT / "st.txt").read_text().strip() == "v1"
    assert runner.run_recipe("norollback") == 3
    assert runner.run_recipe("missing") == 2


def test_checks_detect_only_what_exists(tmp_path):
    assert runner.detect_checks(tmp_path) == []
    (tmp_path / "package.json").write_text('{"scripts": {"test": "echo ok", "lint": "echo ok"}}')
    labels = [c[0] for c in runner.detect_checks(tmp_path)]
    if any(Path(p, "npm").exists() for p in os.environ.get("PATH", "").split(os.pathsep)):
        assert any("npm run test" in l for l in labels) and any("npm run lint" in l for l in labels)


# ------------------------------------------------------------------ MCP over the experts
def test_mcp_manages_experts_end_to_end():
    def call(name, args):
        return mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]

    names = [t["name"] for t in mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]
    assert {"experts_create", "experts_update", "experts_delete", "experts_read"} <= set(names)
    assert "Saved" in call("experts_create", {"name": "UnitExpert", "angle": "angle a", "method": "step 1"})["content"][0]["text"]
    assert "Updated" in call("experts_update", {"name": "UnitExpert", "method": "step 1\nstep 2"})["content"][0]["text"]
    assert "angle a" in call("experts_read", {"name": "UnitExpert"})["content"][0]["text"]
    assert call("experts_create", {"name": "!", "angle": "a", "method": "m"}).get("isError")
    assert "Deleted" in call("experts_delete", {"name": "UnitExpert"})["content"][0]["text"]
    assert mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "nope"})["error"]["code"] == -32601


# ------------------------------------------------------------------ nothing on the chain side is made up
def test_address_encodings_match_published_vectors():
    from app.near_chain import addresses as a

    assert a.keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    assert a.ripemd160(b"abc").hex() == "8eb208f7e05d987a9b044a8e98c6b087f15a0bfc"
    gx = bytes.fromhex("79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798")
    gy = bytes.fromhex("483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8")
    assert a.evm_address(gx + gy) == "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf"          # private key 1
    assert a.bitcoin_address(gx + gy, testnet=False) == "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"  # BIP-173


def test_derivation_never_invents_an_address_when_the_contract_is_unreachable(monkeypatch):
    from app.near_chain.mpc import ChainSignaturesClient

    client = ChainSignaturesClient()

    async def unreachable(*_a, **_k):
        return None

    monkeypatch.setattr(client, "_view", unreachable)
    res = asyncio.run(client.derive_address("ethereum", "1"))
    assert "error" in res and "derived_address" not in res


def test_telemetry_reports_none_not_plausible_constants():
    from app.board.telemetry import BoardTelemetry

    t = BoardTelemetry()
    t.is_jetson = False
    monkey_which = __import__("shutil").which
    __import__("shutil").which = lambda *_a, **_k: None   # no nvidia-smi, no tegrastats
    try:
        t._gpu_cache["v"] = None
        gpu = t._get_gpu_metrics()
    finally:
        __import__("shutil").which = monkey_which
    assert gpu["load_percent"] is None and gpu["power_watts"] is None
    assert gpu["temperature_c"] not in (41.5, 41.0, 42.0)


def test_unpaid_or_unknown_payments_buy_nothing():
    from app.near_agent.services import AgentEconomyService, PaymentError

    svc = AgentEconomyService()
    svc._tasks = []
    for bad in ("not-a-hash", "1" * 10):
        with pytest.raises(PaymentError):
            asyncio.run(svc.verify_payment(bad, "x.testnet", 0.05))
    assert svc.get_economy_metrics()["total_earned_near"] == 0


def test_audit_entry_without_funds_says_not_anchored(monkeypatch):
    from app.near_chain import audit
    from app.near_chain.onchain import near_onchain

    async def broke(*_a, **_k):
        return {"exists": False, "balance_near": 0}

    monkeypatch.setattr(near_onchain, "get_account_status", broke)
    trail = audit.OnChainAuditTrail()

    async def go():
        entry = trail.record_action("a1", "shell_execution", "t", "op", {"command": "x"})
        await asyncio.sleep(0.2)
        return entry

    entry = asyncio.run(go())
    assert entry.status == "not_anchored" and entry.tx_hash is None and entry.verified_on_chain is False and "no funds" in entry.reason
