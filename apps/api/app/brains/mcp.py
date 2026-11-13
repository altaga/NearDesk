"""
The operator's experts, exposed as MCP tools.

One JSON-RPC endpoint (POST /v1/mcp) so an external agent (an editor, another assistant) can list, search,
read, create, change and remove the experts a chat can call with @Name, without touching the database. The
caller must hold a valid desk session, like every other route: this adds a doorway to the experts, not a
way around the login.
"""

from typing import Any, Dict

from . import service

_SERVER_INFO = {"name": "neardesk-experts", "version": "0.1.0"}

_STR = {"type": "string"}
_TOOLS = [
    {"name": "experts_list", "description": "List the expert profiles a conversation can call with @Name.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "experts_search", "description": "Find experts whose name, angle or method mention the query.", "inputSchema": {"type": "object", "properties": {"query": _STR}, "required": ["query"]}},
    {"name": "experts_read", "description": "Read one expert as a markdown profile.", "inputSchema": {"type": "object", "properties": {"name": _STR}, "required": ["name"]}},
    {"name": "experts_create", "description": "Create an expert, or replace an existing one with the same name. 'angle' is the perspective, 'method' the procedure it follows.",
     "inputSchema": {"type": "object", "properties": {"name": _STR, "angle": _STR, "method": _STR}, "required": ["name", "angle", "method"]}},
    {"name": "experts_update", "description": "Change the angle and/or method of an existing expert; fields you leave out are kept.",
     "inputSchema": {"type": "object", "properties": {"name": _STR, "angle": _STR, "method": _STR}, "required": ["name"]}},
    {"name": "experts_delete", "description": "Delete an expert.", "inputSchema": {"type": "object", "properties": {"name": _STR}, "required": ["name"]}},
]


def _summary(b) -> str:
    return f"@{b.name}: {b.angle}"


def profile_markdown(b) -> str:
    return f"# @{b.name}\n\n## Angle\n{b.angle}\n\n## Method\n{b.method}\n"


def _text(text: str, error: bool = False) -> Dict[str, Any]:
    result: Dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if error:
        result["isError"] = True
    return result


def _call(params: Dict[str, Any]) -> Dict[str, Any]:
    name = str(params.get("name") or "")
    args = params.get("arguments") or {}
    try:
        if name == "experts_list":
            return _text("\n".join(_summary(b) for b in service.list_brains()) or "No experts yet.")
        if name == "experts_search":
            q = str(args.get("query") or "").lower().strip()
            hits = [b for b in service.list_brains() if q and q in f"{b.name} {b.angle} {b.method}".lower()]
            return _text("\n".join(_summary(b) for b in hits) or "No matching expert.")
        if name == "experts_read":
            b = service.get_brain(str(args.get("name") or ""))
            return _text(profile_markdown(b)) if b else _text("No such expert.", True)
        if name == "experts_create":
            b = service.create_or_update_brain(str(args.get("name") or ""), str(args.get("angle") or ""), str(args.get("method") or ""))
            return _text(f"Saved @{b.name}.")
        if name == "experts_update":
            current = service.get_brain(str(args.get("name") or ""))
            if not current:
                return _text("No such expert. Use experts_create.", True)
            b = service.create_or_update_brain(current.name, str(args.get("angle") or current.angle), str(args.get("method") or current.method))
            return _text(f"Updated @{b.name}.")
        if name == "experts_delete":
            return _text("Deleted.") if service.delete_brain(str(args.get("name") or "")) else _text("No such expert.", True)
    except ValueError as exc:
        return _text(str(exc), True)
    return _text("Unknown tool.", True)


def handle(message: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch one JSON-RPC 2.0 message."""
    method = str(message.get("method") or "")
    mid = message.get("id")
    if method == "initialize":
        result: Dict[str, Any] = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": _SERVER_INFO}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        result = _call(message.get("params") or {})
    elif method.startswith("notifications/"):
        return {"jsonrpc": "2.0"}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}
