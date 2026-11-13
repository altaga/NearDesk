import subprocess
import os
from pathlib import Path
from typing import Optional, Dict, Any, List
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


def propose_or_write(path: str, content: str, reason: str = "") -> Dict[str, Any]:
    """New file: write it. Existing file: park a diff behind the operator gate; nothing is written yet."""
    import difflib
    from app.edge.files import resolve_path, DESK_ROOT
    target = resolve_path(path)
    if target == DESK_ROOT or target.is_dir():
        return {"ok": False, "error": "That is not a file path inside the workspace."}
    if not target.exists():
        return fs_write(path, content)
    try:
        old = target.read_text(encoding="utf-8")
    except Exception as exc:
        return {"ok": False, "error": f"Cannot read the existing file: {exc}"}
    if old == content:
        return {"ok": True, "unchanged": True, "path": path}
    if len(old) > 100_000 or len(content) > 100_000:
        return {"ok": False, "error": "File too large to propose a reviewable change (100 KB max)."}
    diff = "".join(difflib.unified_diff(old.splitlines(True), content.splitlines(True), f"a/{path}", f"b/{path}", n=3))
    req = approval_manager.create_request(
        action_type="file_patch",
        title=f"Change {path}",
        description=reason or f"The agent proposes a change to {path}.",
        payload={"path": path, "old": old, "new": content, "diff": diff[:30_000]},
        risk_level="medium",
    )
    return {"requires_approval": True, "request_id": req.id, "status": "pending_operator_approval", "path": path, "diff_preview": diff[:1500]}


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
            "description": "Fetch a cross-chain swap quote from the NEAR Intents solver network (1Click swaps).",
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
    _fn("write_file", "Create a text file in the board workspace, or propose a change to an existing one (relative path). A NEW file is written at once. Changing an EXISTING file only creates a proposal with a diff that the operator must approve. Use it for code, scripts and notes; run them afterwards with execute_command.",
        {"path": {"type": "string", "description": "Relative file path"}, "content": {"type": "string", "description": "Full new file content"}, "reason": {"type": "string", "description": "One line: why this change"}},
        ["path", "content"]),
    _fn("browser_open", "Open a URL in the board's headless Chromium and return the page title and text excerpt.",
        {"url": {"type": "string", "description": "http(s) URL"}}, ["url"]),
    _fn("near_swap_prepare", "Prepare a cross-chain swap through NEAR Intents (1Click). Nothing moves until the operator approves it in the Approval Gate.",
        {"asset_in": {"type": "string"}, "asset_out": {"type": "string"}, "amount_in": {"type": "string"},
         "recipient": {"type": "string", "description": "Destination address/account on the output chain"}},
        ["asset_in", "asset_out", "amount_in"]),
    _fn("web_search", "Search the web (DuckDuckGo) and return titles, URLs and snippets. Open a result with browser_open to read it.",
        {"query": {"type": "string"}, "limit": {"type": "integer", "description": "1-8, default 5"}}, ["query"]),
    _fn("work_note", "Write down durable work state for THIS chat: what you are doing, decisions, file names, next steps. It is shown to you again every turn and survives history compression. Keep each note short.",
        {"text": {"type": "string"}}, ["text"]),
    _fn("list_jobs", "List the background jobs running on the board."),
    _fn("enqueue_job", "Start a durable background job/agent on the board.",
        {"name": {"type": "string"}, "kind": {"type": "string", "enum": ["agent", "daemon", "task"]}, "details": {"type": "string"}}, ["name"]),
    _fn("list_vault_secrets", "List the NAMES of secrets in the board vault (never values). Commands can use them as environment variables."),
]

async def dispatch_tool(name: str, arguments: Dict[str, Any], session_token: Optional[str] = None, session_id: Optional[str] = None) -> Dict[str, Any]:
    """Execute tool call or route through approval gate."""
    
    if name == "near_derive_address":
        chain = arguments.get("chain", "ethereum")
        path = arguments.get("derivation_path", "1")
        return chain_signatures.derive_address(chain=chain, derivation_path=path)

    elif name == "near_intent_quote":
        asset_in = arguments.get("asset_in", "SOL")
        asset_out = arguments.get("asset_out", "NEAR")
        amount_in = arguments.get("amount_in", "1")
        try:
            return await near_intents.get_quote(asset_in, asset_out, amount_in)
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
        return propose_or_write(arguments.get("path", ""), arguments.get("content", ""), str(arguments.get("reason", "")))

    elif name == "browser_open":
        url = str(arguments.get("url", ""))
        if not url.startswith(("http://", "https://")):
            return {"error": "Only http(s) URLs can be opened."}
        return await browser_runtime.execute_action(action="navigate", url=url, selector=None, text=None)

    elif name == "near_swap_prepare":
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

    elif name == "enqueue_job":
        return jobs_manager.enqueue_job(arguments.get("name", "job"), arguments.get("kind", "task"), arguments.get("details", ""))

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
