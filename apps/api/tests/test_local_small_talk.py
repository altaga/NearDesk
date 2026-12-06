"""
Greetings reach the board's local model without tools; anything that could need one keeps them.
Runs under pytest or directly: `python tests/test_local_small_talk.py`.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.chat import engine as engine_module
from app.chat.desk_tools import TOOL_DEFINITIONS
from app.router.auto import is_small_talk

GREETINGS = ["hi", "Hello!", "hey Nova", "hi there, how are you?", "what can you do?", "who are you",
             "hola", "¡Hola! ¿Qué tal?", "buenos días", "muchas gracias", "thanks :)"]
NEEDS_TOOLS = ["yes", "ok", "yes, do it", "vale", "hi, list my files", "hola, borra el archivo", "history",
               "what can you do with notes.txt", "show pending approvals", "", "   ", "!!!"]


def test_greetings_are_small_talk():
    assert [m for m in GREETINGS if not is_small_talk(m)] == []


def test_everything_else_is_not():
    assert [m for m in NEEDS_TOOLS if is_small_talk(m)] == []


def _tools_offered(message: str):
    seen = []

    async def status():
        return {"available": True, "model": "test", "url": "http://local"}

    async def chat(msgs, tools=None, **_):
        seen.append(tools)
        return {"ok": True, "result": {"choices": [{"message": {"content": "reply"}}]}}

    original = engine_module.local_llm.status, engine_module.local_llm.chat
    engine_module.local_llm.status, engine_module.local_llm.chat = status, chat
    try:
        asyncio.run(engine_module.chat_engine.process_message([{"role": "user", "content": message}], model_tier="local"))
    finally:
        engine_module.local_llm.status, engine_module.local_llm.chat = original
    return seen


def test_local_greeting_gets_no_tools():
    assert _tools_offered("hi") == [None]


def test_local_request_keeps_tools():
    assert _tools_offered("write a haiku to poem.txt") == [TOOL_DEFINITIONS]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
