"""
Automatic routing: which tier should answer this message?

Cheapest first. Plain rules decide the clear cases (no model call at all); only a message the rules cannot place
is put to the board's local model. Local costs nothing; light/smart/heavy are the cloud tiers, in order of cost.
Only boards that really have a local model offer this (see board/capabilities.py).
"""

import re
from typing import Tuple

from app.near_ai import local as local_llm

# Pattern matchers for tier picking. English is canonical; Spanish aliases stay so ES operator prompts still route.
_CODE = re.compile(r"```|\b(def |class |function |import |traceback|stack ?trace|exception|segfault|refactor|debug|bug|compile|regex|sql|algorithm|c\+\+|python|typescript|rust)\b", re.I)
_LONG_JOB = re.compile(r"\b(research|investiga|investigate|plan (a|the|an)|architecture|arquitectura|step by step|paso a paso|end[- ]to[- ]end|build me|crea un proyecto|migrate|audit)\b", re.I)
_ACTION = re.compile(r"\b(run|execute|ejecuta|corre|list|lista|open|abre|search|busca|read|lee|write|escribe|create|crea|install|instala|deploy|start|inicia|stop|detén|delete|borra|swap|quote|derive|sign|convert|convierte|send|envia|envía|transfer|exchange|bridge|wrap|cambia|manda|mándalo|mandalo|pay|paga)\b", re.I)
_CHAT = re.compile(r"^\s*(hi|hello|hey|hola|buenas|thanks|gracias|ok|okay|vale|who are you|qui[eé]n eres|what can you do|qu[eé] puedes hacer)\b", re.I)


async def pick(message: str) -> Tuple[str, str]:
    """(tier, reason). Tier is one of local | light | smart | heavy."""
    text = message.strip()
    n = len(text)
    if _LONG_JOB.search(text) or n > 1500:
        return "heavy", "long_multi_step_job"
    if _CODE.search(text) or n > 600:
        return "smart", "code_or_long_reasoning"
    if _ACTION.search(text):
        return "light", "needs_tools"            # cloud models call tools more reliably than a small local one
    if n <= 40 or _CHAT.search(text):
        return "local", "short_chat"
    guess = await local_llm.classify_tier(text)
    if guess:
        return guess, "local_model_judgement"
    return "light", "default"
