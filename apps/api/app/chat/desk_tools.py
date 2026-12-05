import subprocess
import os
from pathlib import Path
from typing import Optional, Dict, Any, List
from app.config import settings
from app.auth.session import is_judge_token
from app.near_ai.client import near_ai_client
from app.near_ai.cloud import cloud_gateway, summarize_attestation
from app.near_chain.mpc import chain_signatures
from app.near_intents.swap import near_intents, IntentsError
from app.guardrails.approval import approval_manager
from app.board.telemetry import telemetry_collector
from app.edge.files import list_files as fs_list, read_file as fs_read, write_file as fs_write
from app.browser.runtime import browser_runtime
from app.jobs.manager import jobs_manager
from app.vault import service as vault_service


_MANIFEST = settings.DATA_DIR / "agent_files.json"


def _digest(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _manifest() -> Dict[str, str]:
    import json as _json
    try:
        return _json.loads(_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(path: str, text: str) -> None:
    import json as _json
    m = _manifest()
    m[path] = _digest(text)
    try:
        _MANIFEST.write_text(_json.dumps(m), encoding="utf-8")
    except OSError:
        pass


_AUTO_WRITE_SESSIONS: set = set()


def allow_new_files(session_id: str) -> None:
    """A chat the operator started for a job that writes its own output (research) may create files without asking."""
    _AUTO_WRITE_SESSIONS.add(session_id)


def propose_or_write(path: str, content: str, reason: str = "", append: bool = False, allow_new: bool = False) -> Dict[str, Any]:
    """
    Every change to the workspace waits for the operator: a NEW file shows its content, an existing file shows a
    diff, and nothing is written until it is approved. Two exceptions: a file the agent already created and
    nobody has touched since (it can keep building it), and chats the operator started for a job that writes its
    own output (research).
    """
    import difflib
    from app.edge.files import resolve_path, DESK_ROOT, PathEscapeError
    try:
        target = resolve_path(path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    if target == DESK_ROOT.resolve() or target.is_dir():
        return {"ok": False, "error": "That is not a file path inside the workspace."}
    if not target.exists():
        if allow_new:
            res = fs_write(path, content)
            if res.get("ok"):
                _remember(path, content)
            return res
        diff = "".join(difflib.unified_diff([], content.splitlines(True), "/dev/null", f"b/{path}", n=3))
        req = approval_manager.create_request(
            action_type="file_patch",
            title=f"Create {path}",
            description=reason or f"The agent wants to create {path}.",
            payload={"path": path, "old": None, "new": content, "diff": diff[:30_000]},
            risk_level="medium",
        )
        return {"requires_approval": True, "request_id": req.id, "status": "pending_operator_approval", "path": path, "diff_preview": diff[:1500]}
    try:
        old = target.read_text(encoding="utf-8")
    except Exception as exc:
        return {"ok": False, "error": f"Cannot read the existing file: {exc}"}
    new_text = old + content if append else content
    if old == new_text:
        return {"ok": True, "unchanged": True, "path": path}
    if _manifest().get(path) == _digest(old):
        res = fs_write(path, new_text)  # still exactly what the agent last wrote: nobody else's work to protect
        if res.get("ok"):
            _remember(path, new_text)
        return res
    if len(old) > 100_000 or len(new_text) > 100_000:
        return {"ok": False, "error": "File too large to propose a reviewable change (100 KB max)."}
    diff = "".join(difflib.unified_diff(old.splitlines(True), new_text.splitlines(True), f"a/{path}", f"b/{path}", n=3))
    req = approval_manager.create_request(
        action_type="file_patch",
        title=f"Change {path}",
        description=reason or f"The agent proposes a change to {path}.",
        payload={"path": path, "old": old, "new": new_text, "diff": diff[:30_000]},
        risk_level="medium",
    )
    return {"requires_approval": True, "request_id": req.id, "status": "pending_operator_approval", "path": path, "diff_preview": diff[:1500]}


def propose_job(name: str, kind: str, command: str, details: str, port: Optional[int], requested_by: Optional[str]) -> Dict[str, Any]:
    """A background job is a command the board will keep running: the operator approves it first."""
    from app.guardrails.policy import check_command
    command = (command or "").strip()
    if not command:
        return {"ok": False, "error": "A job needs a command."}
    refused = check_command(command)
    if refused:
        return {"ok": False, "error": f"Refused by policy ({refused})."}
    kind = kind if kind in ("service", "task", "check", "research", "deploy") else "task"
    req = approval_manager.create_request(
        action_type="job_start",
        title=f"Start {kind}: {name[:40]}",
        description=f"Run `{command[:300]}` in the background on the board.",
        payload={"name": name, "kind": kind, "command": command, "details": details, "port": port, "requested_by": requested_by},
        risk_level="high",
    )
    return {"requires_approval": True, "request_id": req.id, "approval_id": req.id, "status": "pending_operator_approval"}


async def request_swap_approval(asset_in: str, asset_out: str, amount_in: str, recipient: str, slippage_bps: int, requested_by: str) -> Dict[str, Any]:
    """Quote a swap and put it behind the operator gate. Shared by the HTTP route and the agent tool."""
    if recipient.lower().endswith(".testnet"):
        raise IntentsError("NEAR Intents settles on mainnet: a .testnet account cannot receive a swap. Give a mainnet recipient or leave it empty.")
    intent = await near_intents.prepare_swap_intent(
        asset_in=asset_in, asset_out=asset_out, amount_in=amount_in,
        recipient_account=recipient, slippage_tolerance_bps=slippage_bps,
    )
    approval = approval_manager.create_request(
        action_type="intent_swap",
        title=f"1Click swap: {intent['amount_in']} {intent['asset_in']} -> {intent['asset_out']}",
        description=intent["description"],
        payload={
            "asset_in": intent["asset_in"], "asset_out": intent["asset_out"], "amount_in": intent["amount_in"],
            "expected_out": intent["expected_out"], "min_amount_out": intent["min_amount_out"],
            "recipient": intent["recipient"], "quote_id": intent["quote_id"], "quote": intent["quote"],
            "asset_in_ref": asset_in, "asset_out_ref": asset_out,
            "requested_by": requested_by,
        },
        risk_level="high",
    )
    return {
        "requires_approval": True, "request_id": approval.id, "approval_id": approval.id,
        "status": "pending_operator_approval", "intent": intent,
    }

# Tool Definitions (JSON Schema for OpenAI / NEAR AI Cloud function calling)
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "near_derive_address",
            "description": "Derive a foreign blockchain address (Ethereum, Bitcoin, Solana, Base) from a NEAR account using NEAR Chain Signatures MPC.",
            "parameters": {
                "type": "object",
                "properties": {
                    "chain": {
                        "type": "string",
                        "enum": ["ethereum", "bitcoin", "solana", "base", "arbitrum"],
                        "description": "The foreign blockchain network"
                    },
                    "derivation_path": {
                        "type": "string",
                        "description": "Subaccount or key path, e.g. '1', '2', 'trade-bot'"
                    }
                },
                "required": ["chain"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "near_intent_quote",
            "description": "Fetch a cross-chain swap quote from the NEAR Intents solver network (1Click swaps). Nothing moves. Name an asset on a specific chain as SYMBOL@chain (USDC@eth, SOL@sol, BTC@btc). Give the recipient (an address on the destination chain) when the destination is not NEAR.",
            "parameters": {
                "type": "object",
                "properties": {
                    "asset_in": {
                        "type": "string",
                        "description": "Source asset (e.g. 'SOL', 'NEAR', 'ETH', 'BTC', 'USDC_NEAR')"
                    },
                    "asset_out": {
                        "type": "string",
                        "description": "Destination asset (e.g. 'NEAR', 'SOL', 'ETH', 'BTC', 'USDT_NEAR')"
                    },
                    "amount_in": {
                        "type": "string",
                        "description": "Input amount (e.g. '1.5')"
                    },
                    "recipient": {
                        "type": "string",
                        "description": "Address that receives the output on the destination chain (e.g. a 0x address for Ethereum)"
                    }
                },
                "required": ["asset_in", "asset_out", "amount_in"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "near_budget_status",
            "description": "Check current NEAR AI Cloud USD spend, tokens consumed, and remaining balance against the strict $10.00 ceiling.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "near_tee_attestation",
            "description": "Verify, now, that the model behind a tier runs in a confidential computing enclave (Intel TDX + NVIDIA GPUs). The verification is done by the NearDesk cloud with a fresh nonce; a model served by an external provider is reported as not confidential.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tier": {"type": "string", "enum": ["light", "smart", "heavy"], "description": "Tier whose model to check (default light)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "execute_command",
            "description": "Execute a shell command on the board (runs in the workspace). Automatically triggers an Approval Gate. Vault secrets are available to the command as environment variables (see list_vault_secrets for names, e.g. use $NAME); their values are redacted from the output and you can never read them.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute"
                    }
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read contents of a file on the board disk.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute or relative file path"
                    }
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_board_metrics",
            "description": "Fetch real-time hardware telemetry from the Jetson board (CPU, GPU, RAM, temperature, power).",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    }
]

def _fn(name, description, properties=None, required=None):
    params = {"type": "object", "properties": properties or {}}
    if required:
        params["required"] = required
    return {"type": "function", "function": {"name": name, "description": description, "parameters": params}}


TOOL_DEFINITIONS += [
    _fn("list_files", "List a directory inside the board workspace (relative path, default '.').",
        {"path": {"type": "string", "description": "Relative directory"}}),
    _fn("write_file", "Create a text file in the board workspace, or propose a change to an existing one (relative path). Creating a NEW file and changing an EXISTING one both create a proposal (the content or a diff) that the operator must approve first. Use it for code, scripts and notes; run them afterwards with execute_command.",
        {"path": {"type": "string", "description": "Relative file path"}, "content": {"type": "string", "description": "Full new file content"}, "reason": {"type": "string", "description": "One line: why this change"}, "append": {"type": "boolean", "description": "Append content to the file instead of replacing it. Use it to write a long file in several short parts."}},
        ["path", "content"]),
    _fn("browser_open", "Open a URL in the board's headless Chromium and return the page title and text excerpt.",
        {"url": {"type": "string", "description": "http(s) URL"}}, ["url"]),
    _fn("browser_act", "Interact with the page open in the board's browser: click (CSS selector or text=Label), type (selector + text), press (a key, e.g. Enter), scroll (pixels), back, read (current page text). Needs Chromium on the board; says so when it is not installed.",
        {"action": {"type": "string", "enum": ["click", "type", "press", "scroll", "back", "read"]}, "selector": {"type": "string"}, "text": {"type": "string"}}, ["action"]),
    _fn("near_swap_prepare", "Prepare a cross-chain swap through NEAR Intents (1Click). Nothing moves until the operator approves it in the Approval Gate. Name an asset on a specific chain as SYMBOL@chain (USDC@eth for USDC on Ethereum, SOL@sol, BTC@btc, USDC@near); a bare symbol picks its main chain. The recipient must be an address on the DESTINATION chain (a 0x address for Ethereum). The source asset must be a NEAR token the board wallet holds (NEAR means wNEAR).",
        {"asset_in": {"type": "string"}, "asset_out": {"type": "string"}, "amount_in": {"type": "string"},
         "recipient": {"type": "string", "description": "Destination address/account on the output chain"}},
        ["asset_in", "asset_out", "amount_in"]),
    _fn("web_search", "Search the web (DuckDuckGo) and return titles, URLs and snippets. Open a result with browser_open to read it.",
        {"query": {"type": "string"}, "limit": {"type": "integer", "description": "1-8, default 5"}}, ["query"]),
    _fn("work_note", "Write down durable work state for THIS chat: what you are doing, decisions, file names, next steps. It is shown to you again every turn and survives history compression. Keep each note short.",
        {"text": {"type": "string"}}, ["text"]),
    _fn("list_jobs", "List the background jobs running on the board."),
    _fn("start_job", "Run a command as a background job on the board (a dev server, a build, a script) and keep it running after this chat ends. Needs the operator's approval. Runs in the workspace; vault secrets are in its environment. Use kind 'service' for long-running processes and give its port if it serves a web page.",
        {"name": {"type": "string"}, "command": {"type": "string"}, "kind": {"type": "string", "enum": ["service", "task"]}, "port": {"type": "integer"}, "details": {"type": "string"}}, ["name", "command"]),
    _fn("job_logs", "Read the latest output of a background job (secrets redacted).",
        {"job_id": {"type": "string"}}, ["job_id"]),
    _fn("list_vault_secrets", "List the NAMES of secrets in the board vault (never values). Commands can use them as environment variables."),
]

# What an evaluator (judge_readonly) session may make the agent do: look, never change anything.
_JUDGE_TOOLS = {
    "near_derive_address", "near_intent_quote", "near_budget_status", "near_tee_attestation",
    "get_board_metrics", "read_file", "list_files", "web_search",
    "list_jobs", "job_logs",
}

async def dispatch_tool(name: str, arguments: Dict[str, Any], session_token: Optional[str] = None, session_id: Optional[str] = None) -> Dict[str, Any]:
    """Execute tool call or route through approval gate."""

    if name not in _JUDGE_TOOLS and is_judge_token(session_token):
        return {"ok": False, "error": "This evaluator session is read-only: the desk can look and answer, but it will not change anything."}

    if name == "near_derive_address":
        chain = arguments.get("chain", "ethereum")
        path = arguments.get("derivation_path", "1")
        return await chain_signatures.derive_address(chain=chain, derivation_path=path)

    elif name == "near_intent_quote":
        asset_in = arguments.get("asset_in", "SOL")
        asset_out = arguments.get("asset_out", "NEAR")
        amount_in = arguments.get("amount_in", "1")
        try:
            quote = await near_intents.get_quote(asset_in, asset_out, amount_in, recipient=arguments.get("recipient") or None)
            # what the desk needs to offer "Authorize" under this quote
            return {**quote, "request": {"asset_in": asset_in, "asset_out": asset_out, "amount_in": str(amount_in), "recipient": arguments.get("recipient") or ""}}
        except IntentsError as exc:
            return {"ok": False, "error": str(exc)}

    elif name == "near_budget_status":
        # The ledger lives in the cloud, not on this board: ask it with the operator's own session.
        status = await cloud_gateway.budget(session_token)
        return status or {"ok": False, "error": "The cloud ledger could not be read right now."}

    elif name == "near_tee_attestation":
        tier = arguments.get("tier") if arguments.get("tier") in ("light", "smart", "heavy") else "light"
        return summarize_attestation(await cloud_gateway.attestation(session_token, tier))

    elif name == "get_board_metrics":
        return telemetry_collector.get_metrics()

    elif name == "read_file":
        res = fs_read(arguments.get("path", ""))
        if not res.get("ok"):
            return {"error": res.get("error", "File not found")}
        return {"path": res["path"], "content": res["content"][:4000], "truncated": res.get("truncated") or len(res["content"]) > 4000}

    elif name == "list_files":
        return fs_list(arguments.get("path", "."))

    elif name == "write_file":
        return propose_or_write(arguments.get("path", ""), arguments.get("content", ""), str(arguments.get("reason", "")), bool(arguments.get("append")), session_id in _AUTO_WRITE_SESSIONS)

    elif name == "browser_open":
        from app.browser.runtime import public_http_url_or_error

        url = str(arguments.get("url", ""))
        blocked = public_http_url_or_error(url)
        if blocked:
            return {"error": blocked}
        return await browser_runtime.execute_action(action="navigate", url=url, selector=None, text=None)

    elif name == "browser_act":
        return await browser_runtime.execute_action(action=str(arguments.get("action", "")), url=None, selector=arguments.get("selector"), text=arguments.get("text"))

    elif name == "near_swap_prepare":
        dest = str(arguments.get("asset_out", "")).strip()
        if "@" not in dest and dest.upper() not in ("NEAR", "WNEAR", ""):
            # a bare symbol silently picks one chain (USDC lands on Arbitrum): make the agent name the chain
            return {"ok": False, "error": f"Name the destination chain: {dest}@sol for Solana, {dest}@base for Base, {dest}@arb for Arbitrum, {dest}@eth for Ethereum. Nothing was prepared."}
        try:
            return await request_swap_approval(
                arguments.get("asset_in", ""), arguments.get("asset_out", ""), str(arguments.get("amount_in", "")),
                arguments.get("recipient") or "", 100, "agent",
            )
        except IntentsError as exc:
            return {"ok": False, "error": str(exc)}

    elif name == "web_search":
        from app.tools.websearch import search as web_search
        limit = max(1, min(int(arguments.get("limit") or 5), 8))
        return await web_search(str(arguments.get("query", "")), limit)

    elif name == "work_note":
        if not session_id:
            return {"ok": False, "error": "Work notes belong to a chat session; this call has none."}
        from app.chat import sessions as chat_sessions
        return {"ok": True, "notes": chat_sessions.append_notes(session_id, str(arguments.get("text", "")))}

    elif name == "list_jobs":
        return {"jobs": jobs_manager.list_jobs()}

    elif name == "start_job":
        return propose_job(arguments.get("name", "job"), arguments.get("kind", "task"), arguments.get("command", ""),
                           arguments.get("details", ""), arguments.get("port"), "agent")

    elif name == "job_logs":
        text = jobs_manager.logs(str(arguments.get("job_id", "")), 4000)
        return {"ok": text is not None, "logs": text} if text is not None else {"ok": False, "error": "Job not found."}

    elif name == "list_vault_secrets":
        return {"secrets": [s["name"] if isinstance(s, dict) else s for s in vault_service.list_secrets()]}

    elif name == "execute_command":
        cmd = arguments.get("command", "")
        # High-risk action -> Approval Gate triggered!
        req = approval_manager.create_request(
            action_type="shell_execution",
            title=f"Execute: {cmd[:40]}",
            description=f"Agent wants to execute shell command on the board: `{cmd}`",
            payload={"command": cmd},
            risk_level="high"
        )
        return {
            "requires_approval": True,
            "request_id": req.id,
            "status": "pending_operator_approval",
            "message": f"Shell command '{cmd}' has been placed in the NearDesk Approval Queue."
        }

    return {"error": f"Unknown tool: {name}"}
