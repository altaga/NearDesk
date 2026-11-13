"""
The board's own language model (Ollama), for boards that have one.

Runs entirely on the board: no credits, no cloud call, nothing leaves the device. A board only offers it when
Ollama is really answering AND the configured model is really downloaded (see `status`); otherwise the local
tier does not exist for that board, and nothing in the desk pretends it does.
"""

import json
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings

logger = logging.getLogger("neardesk.local_llm")

_status_cache: Dict[str, Any] = {"t": 0.0, "v": None}
STATUS_TTL = 10.0


async def status(force: bool = False) -> Dict[str, Any]:
    """{"available": bool, "model": str | None, "url": str}. Cached for a few seconds."""
    now = time.time()
    if not force and _status_cache["v"] is not None and now - _status_cache["t"] < STATUS_TTL:
        return _status_cache["v"]
    url = (settings.OLLAMA_URL or "").rstrip("/")
    model = (settings.OLLAMA_MODEL or "").strip()
    result: Dict[str, Any] = {"available": False, "model": None, "url": url}
    if url and model:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                res = await client.get(f"{url}/api/tags")
            names = {m.get("name") for m in res.json().get("models", [])} if res.status_code == 200 else set()
            if model in names or f"{model}:latest" in names:
                result = {"available": True, "model": model, "url": url}
        except Exception:
            pass
    _status_cache.update({"t": now, "v": result})
    return result


def _to_ollama_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in messages:
        item = {"role": m.get("role"), "content": m.get("content") or ""}
        if m.get("tool_calls"):
            calls = []
            for tc in m["tool_calls"]:
                fn = tc.get("function", {})
                raw = fn.get("arguments", "{}")
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                except ValueError:
                    args = {}
                calls.append({"function": {"name": fn.get("name"), "arguments": args}})
            item["tool_calls"] = calls
        out.append(item)
    return out


async def chat(messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, temperature: float = 0.2, max_tokens: int = 1024) -> Dict[str, Any]:
    """A completion from the local model, shaped like the cloud gateway's answer so the agent loop is the same."""
    st = await status()
    if not st["available"]:
        return {"ok": False, "error": {"code": "LOCAL_UNAVAILABLE", "message": "This board has no local model running."}}
    payload: Dict[str, Any] = {
        "model": st["model"], "messages": _to_ollama_messages(messages), "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens}, "keep_alive": -1,
    }
    if tools:
        payload["tools"] = tools
    started = time.time()
    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            res = await client.post(f"{st['url']}/api/chat", json=payload)
    except Exception as exc:
        return {"ok": False, "error": {"code": "LOCAL_UNREACHABLE", "message": f"The local model did not answer: {exc}"}}
    if res.status_code != 200:
        return {"ok": False, "error": {"code": f"LOCAL_HTTP_{res.status_code}", "message": res.text[:200]}}
    body = res.json()
    msg = body.get("message", {})
    message: Dict[str, Any] = {"role": "assistant", "content": msg.get("content", "")}
    calls = msg.get("tool_calls") or []
    if calls:
        message["tool_calls"] = [
            {"id": f"local_{uuid.uuid4().hex[:8]}", "type": "function",
             "function": {"name": c["function"]["name"], "arguments": json.dumps(c["function"].get("arguments") or {})}}
            for c in calls
        ]
    prompt_tokens, completion_tokens = int(body.get("prompt_eval_count") or 0), int(body.get("eval_count") or 0)
    return {
        "ok": True,
        "tier": "local",
        "model": st["model"],
        "result": {"choices": [{"message": message}], "model": st["model"], "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}},
        "metering": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "cost_usd": 0.0, "seconds": round(time.time() - started, 1)},
    }


async def classify_tier(prompt: str) -> Optional[str]:
    """Ask the local model which tier a borderline prompt needs. None when it cannot tell."""
    system = (
        "Pick the cheapest assistant that can do the task. Answer ONLY with JSON {\"tier\": \"local|light|smart|heavy\"}. "
        "local = greetings, short rewrites, translations, simple facts. light = everyday questions and tool use (files, commands, search). "
        "smart = code, debugging, analysis. heavy = long multi-step projects."
    )
    res = await chat([{"role": "system", "content": system}, {"role": "user", "content": prompt[:600]}], temperature=0.0, max_tokens=24)
    if not res.get("ok"):
        return None
    text = res["result"]["choices"][0]["message"].get("content", "")
    for tier in ("local", "light", "smart", "heavy"):
        if f'"{tier}"' in text:
            return tier
    return None
