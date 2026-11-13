"""
Detached chat turns.

A turn runs as a background task on the board, not inside the HTTP request. The browser starts it, then
polls for progress events. Closing or reloading the tab does not stop it: the reply is saved in the session
either way, and a returning browser just reads the session again.

(Events are polled rather than pushed because every desk call goes through the cloud relay, which carries
request/response, not an open stream.)
"""

import asyncio
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from app.chat import sessions
from app.chat.engine import chat_engine
from app.near_ai.cloud import cloud_gateway
from app.ops import ring

logger = logging.getLogger("neardesk.turns")

KEEP_RECENT = 8           # messages kept verbatim after a compression
COMPRESS_AFTER = 16       # un-summarized messages before the older ones are folded into the summary
TURN_TTL_SECONDS = 3600

_turns: Dict[str, Dict[str, Any]] = {}
_tasks: set = set()


def _emit(turn: Dict[str, Any], kind: str, **data: Any) -> None:
    turn["events"].append({"n": len(turn["events"]), "t": time.time(), "type": kind, **data})


async def _compress(owner: str, sid: str, token: Optional[str]) -> None:
    """Fold older messages into the session summary with a cheap model call."""
    s = sessions.get(owner, sid)
    if not s:
        return
    msgs = [m for m in s["messages"] if m["id"] > s["summarized_upto"] and m["role"] in ("user", "assistant")]
    if len(msgs) <= COMPRESS_AFTER:
        return
    old = msgs[:-KEEP_RECENT]
    transcript = "\n".join(f"{m['role']}: {m['content'][:600]}" for m in old)
    prompt = [
        {"role": "system", "content": "Compress this conversation into at most 12 short bullet points: goals, decisions, facts, file names, open questions. No filler."},
        {"role": "user", "content": (f"Earlier summary:\n{s['summary']}\n\n" if s["summary"] else "") + transcript},
    ]
    res = await cloud_gateway.chat(token, "light", prompt, temperature=0.1)
    if res.get("ok"):
        text = (res["result"]["choices"][0].get("message", {}).get("content") or "").strip()
        if text:
            sessions.set_summary(sid, text, old[-1]["id"])


def start(owner: str, sid: str, text: str, tier: Optional[str], token: Optional[str], max_steps: int = 6) -> Dict[str, Any]:
    """Save the user message and launch the turn. Returns immediately."""
    now = time.time()
    for k in [k for k, v in _turns.items() if now - v["started"] > TURN_TTL_SECONDS]:
        _turns.pop(k, None)
    running = running_turn(owner, sid)
    if running:
        return {"ok": False, "error": "This chat is still working on the previous message.", "turn_id": running}

    sessions.add_message(sid, "user", text)
    sessions.retitle_if_new(sid, text)
    turn = {"id": uuid.uuid4().hex[:12], "session": sid, "owner": owner, "state": "running", "events": [], "started": now, "result": None}
    _turns[turn["id"]] = turn
    task = asyncio.create_task(_run(turn, text, tier, token, max_steps))
    _tasks.add(task)  # keep a reference: a task nobody holds can be collected mid-run
    task.add_done_callback(_tasks.discard)
    return {"ok": True, "turn_id": turn["id"]}


async def _run(turn: Dict[str, Any], text: str, tier: Optional[str], token: Optional[str], max_steps: int = 6) -> None:
    sid, owner = turn["session"], turn["owner"]
    t0 = time.time()
    try:
        s = sessions.get(owner, sid)
        recent = [m for m in s["messages"] if m["id"] > s["summarized_upto"] and m["role"] in ("user", "assistant")][:-1]
        history: List[Dict[str, str]] = [{"role": m["role"], "content": m["content"]} for m in recent[-(COMPRESS_AFTER + KEEP_RECENT):]]
        extra = ""
        if s["summary"]:
            extra += f"\n\n--- SUMMARY OF EARLIER CONVERSATION ---\n{s['summary']}"
        if s["notes"]:
            extra += f"\n\n--- YOUR WORK NOTES FOR THIS CHAT (written earlier by you; keep them true) ---\n{s['notes']}"

        _emit(turn, "started")
        result = await chat_engine.process_message(
            messages=[{"role": "user", "content": text}],
            history=history,
            model_tier=tier,
            session_token=token,
            extra_system=extra,
            on_event=lambda kind, **d: _emit(turn, kind, **d),
            session_id=sid,
            max_steps=max_steps,
        )
        turn["result"] = result
        if result.get("ok"):
            sessions.add_message(sid, "assistant", result.get("content", ""), {
                "tier": result.get("tier"), "model": result.get("model"),
                "tool_executions": result.get("tool_executions", []), "stopped_for": result.get("stopped_for"),
                "metering": result.get("metering"), "fallback_from": result.get("fallback_from"),
            })
            turn["state"] = "done"
        else:
            msg = (result.get("error") or {}).get("message", "The turn failed.")
            sessions.add_message(sid, "assistant", f"(Could not answer: {msg})", {"error": result.get("error")})
            turn["state"] = "failed"
        _emit(turn, "done", state=turn["state"])
        meter = result.get("metering") or {}
        ring.record("chat", f"{result.get('tier')} turn: {len(result.get('tool_executions', []))} tool(s)", ok=bool(result.get("ok")), ms=(time.time() - t0) * 1000,
                    model=result.get("model"), tokens=(meter.get("prompt_tokens") or 0) + (meter.get("completion_tokens") or 0), cost_usd=meter.get("cost_usd"),
                    stopped_for=result.get("stopped_for"))
        try:
            await _compress(owner, sid, token)
        except Exception as exc:  # compression is best-effort
            logger.warning(f"history compression skipped: {exc}")
    except Exception as exc:
        logger.exception("chat turn crashed")
        ring.record("chat", f"turn crashed: {exc}", ok=False, ms=(time.time() - t0) * 1000)
        sessions.add_message(sid, "assistant", f"(The turn crashed on the board: {exc})", {"error": str(exc)})
        turn["state"] = "failed"
        _emit(turn, "done", state="failed")


def events(owner: str, turn_id: str, after: int = 0) -> Optional[Dict[str, Any]]:
    t = _turns.get(turn_id)
    if not t or t["owner"] != owner:
        return None
    return {"turn_id": turn_id, "session": t["session"], "state": t["state"], "events": t["events"][after:], "next": len(t["events"])}


def running_turn(owner: str, sid: str) -> Optional[str]:
    for t in _turns.values():
        if t["session"] == sid and t["owner"] == owner and t["state"] == "running":
            return t["id"]
    return None
