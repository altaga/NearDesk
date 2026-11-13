"""
Chat sessions, kept on the board's disk (SQLite).

A session is a conversation that survives a page reload and a closed tab. Each one also carries:
  - `summary`: older turns compressed into a short text, so a long conversation stays cheap;
  - `notes`:   durable work state the agent wrote down (what it is doing, decisions, file names),
               which is put back in front of the model every turn and is never compressed away.
"""

import json
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from app.config import settings

_DB = settings.DATA_DIR / "chat.db"
_lock = threading.Lock()
MAX_MESSAGE_CHARS = 20_000
MAX_NOTES_CHARS = 4_000


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(_DB), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def _init() -> None:
    with _lock, _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '', summarized_upto INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL,
                content TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}', ts REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
            """
        )


_init()


def _session_row(r: sqlite3.Row) -> Dict[str, Any]:
    return {k: r[k] for k in ("id", "title", "created", "updated")} | {"has_notes": bool(r["notes"])}


def create(owner: str, title: str = "New chat") -> Dict[str, Any]:
    now = time.time()
    sid = uuid.uuid4().hex[:16]
    with _lock, _conn() as c:
        c.execute("INSERT INTO sessions(id, owner, title, created, updated) VALUES (?,?,?,?,?)", (sid, owner, title[:80], now, now))
    return {"id": sid, "title": title[:80], "created": now, "updated": now, "has_notes": False}


def list_sessions(owner: str) -> List[Dict[str, Any]]:
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM sessions WHERE owner=? ORDER BY updated DESC LIMIT 200", (owner,)).fetchall()
    return [_session_row(r) for r in rows]


def get(owner: str, sid: str) -> Optional[Dict[str, Any]]:
    with _lock, _conn() as c:
        r = c.execute("SELECT * FROM sessions WHERE id=? AND owner=?", (sid, owner)).fetchone()
        if not r:
            return None
        msgs = c.execute("SELECT id, role, content, meta, ts FROM messages WHERE session_id=? ORDER BY id", (sid,)).fetchall()
    out = _session_row(r) | {"summary": r["summary"], "notes": r["notes"], "summarized_upto": r["summarized_upto"]}
    out["messages"] = [{"id": m["id"], "role": m["role"], "content": m["content"], "meta": json.loads(m["meta"] or "{}"), "ts": m["ts"]} for m in msgs]
    return out


def delete(owner: str, sids: List[str]) -> int:
    n = 0
    with _lock, _conn() as c:
        for sid in sids:
            if c.execute("SELECT 1 FROM sessions WHERE id=? AND owner=?", (sid, owner)).fetchone():
                c.execute("DELETE FROM messages WHERE session_id=?", (sid,))
                c.execute("DELETE FROM sessions WHERE id=?", (sid,))
                n += 1
    return n


def rename(owner: str, sid: str, title: str) -> bool:
    with _lock, _conn() as c:
        cur = c.execute("UPDATE sessions SET title=? WHERE id=? AND owner=?", (title.strip()[:80] or "Chat", sid, owner))
    return cur.rowcount > 0


def add_message(sid: str, role: str, content: str, meta: Optional[Dict[str, Any]] = None) -> int:
    now = time.time()
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO messages(session_id, role, content, meta, ts) VALUES (?,?,?,?,?)",
            (sid, role, content[:MAX_MESSAGE_CHARS], json.dumps(meta or {}, default=str)[:60_000], now),
        )
        c.execute("UPDATE sessions SET updated=? WHERE id=?", (now, sid))
    return int(cur.lastrowid)


def retitle_if_new(sid: str, first_user_text: str) -> None:
    with _lock, _conn() as c:
        r = c.execute("SELECT title FROM sessions WHERE id=?", (sid,)).fetchone()
        if r and r["title"] == "New chat":
            c.execute("UPDATE sessions SET title=? WHERE id=?", (" ".join(first_user_text.split())[:60] or "Chat", sid))


def set_summary(sid: str, summary: str, upto_message_id: int) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE sessions SET summary=?, summarized_upto=? WHERE id=?", (summary[:3000], upto_message_id, sid))


def append_notes(sid: str, text: str) -> str:
    """Durable work state: appended, deduplicated, capped (the oldest lines fall off first)."""
    with _lock, _conn() as c:
        r = c.execute("SELECT notes FROM sessions WHERE id=?", (sid,)).fetchone()
        if not r:
            return ""
        lines = [l for l in (r["notes"] or "").split("\n") if l.strip()]
        line = " ".join(text.split())[:400]
        if line and line not in lines:
            lines.append(line)
        notes = "\n".join(lines)
        while len(notes) > MAX_NOTES_CHARS and lines:
            lines.pop(0)
            notes = "\n".join(lines)
        c.execute("UPDATE sessions SET notes=? WHERE id=?", (notes, sid))
    return notes
