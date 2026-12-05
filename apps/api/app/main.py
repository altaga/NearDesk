import asyncio
import re
from fastapi import FastAPI, HTTPException, Header, Body, Request, Response, Query, WebSocket, WebSocketDisconnect, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.auth.session import is_judge_token
from app.near_ai.cloud import cloud_gateway
from app.chat.desk_tools import request_swap_approval, propose_job
from app.near_chain.swap_exec import execute_approved_swap, wallet_status
from pydantic import BaseModel
from typing import List, Dict, Any, Optional, Literal
import json
import os

from app.config import settings
from app.board.telemetry import telemetry_collector
from app.board.ws_manager import board_ws_manager
from app.board.pairing import pairing_manager
from app.board import registry_chain
from app.board import identity
from app.near_ai.client import near_ai_client
from app.cloudlink import cloud_link, require_local
from app.near_chain.mpc import chain_signatures
from app.near_chain.onchain import near_onchain
from app.near_chain.keys import key_report
from app.near_chain.audit import audit_trail
from app.near_agent.identity import agent_identity
from app.near_agent.services import agent_economy
from app.near_agent.did import agent_did
from app.near_intents.swap import near_intents, IntentsError
from app.guardrails.approval import approval_manager
from app.chat.engine import chat_engine
from app.chat import sessions as chat_sessions, turns as chat_turns
from app.edge.files import list_files as fs_list, read_file as fs_read, write_file as fs_write, make_dir as fs_mkdir, delete_path as fs_delete, rename_path as fs_rename, upload_file as fs_upload
from app.browser.runtime import browser_runtime
from app.jobs.manager import jobs_manager
from app.memory.manager import memory_manager
from app.vault.routes import router as vault_router
from app.brains.routes import router as brains_router, mcp_router
from app.webrtc import webrtc_manager
from app.auth import near_auth_manager
from app.auth.dependencies import require_session, require_owner, require_setup_session

app = FastAPI(
    title="NearDesk Sovereign Operator API",
    description="Edge AI & NEAR Protocol Agent Node (Chain Signatures, Intents, TEE Verifiable Cloud, Machine Desk Surface)",
    version="0.2.0"
)

# Only the NearDesk desk may talk to this board from a browser. Setup runs in the operator's own
# browser against the board's local address; with "*" ANY website the operator visits could reach an
# unpaired board on their network and start pairing it. Browsers also treat a public page calling a
# local address as a "private network" request (Chrome blocks it unless the board says it allows it),
# so that is allowed explicitly, and only for these origins.
_DESK_ORIGIN_RE = (
    r"^https://neardesk[a-z0-9-]*\.vercel\.app$"      # production and its previews
    r"|^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"  # the desk running next to the board
)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=os.getenv("DESK_ALLOWED_ORIGIN_REGEX") or _DESK_ORIGIN_RE,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_private_network=True,
)

# An evaluator session (the desk's /judging path) may look and start a chat, nothing else. The
# cloud refuses the same calls before they reach the board; this is the board's own check.
_JUDGE_POST = re.compile(r"^/v1/chat/sessions(/[A-Za-z0-9_-]{4,64}/messages)?$")

@app.middleware("http")
async def judge_readonly_guard(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer ") and is_judge_token(auth.split(" ", 1)[1].strip()):
            if not (request.method == "POST" and _JUDGE_POST.match(request.url.path)):
                return JSONResponse({"detail": "Evaluator sessions are read-only."}, status_code=403)
    return await call_next(request)

app.include_router(vault_router)
app.include_router(brains_router)
app.include_router(mcp_router)

# -------------------------------------------------------------
# Operator Session
# -------------------------------------------------------------

@app.get("/v1/auth/session")
async def get_operator_session(session: Dict[str, Any] = Depends(require_session)):
    """Return the identity carried by the caller's session."""
    return {
        "authenticated": True,
        "account_id": session.get("sub"),
        "public_key": session.get("pk"),
        "role": session.get("role"),
        "is_owner": bool(session.get("is_owner", False)),
        "network": session.get("network"),
        "expires_at": session.get("exp"),
    }


# -------------------------------------------------------------
# Data Models
# -------------------------------------------------------------
class ChatRequest(BaseModel):
    messages: List[Dict[str, str]]
    history: Optional[List[Dict[str, Any]]] = None
    tier: Optional[Literal["light", "smart", "heavy", "local", "auto"]] = None

class DeriveAddressRequest(BaseModel):
    chain: str
    derivation_path: str = "1"
    account_id: Optional[str] = None

class IntentQuoteRequest(BaseModel):
    asset_in: str
    asset_out: str
    amount_in: str
    slippage_bps: int = 50
    recipient: Optional[str] = None

class IntentPrepareRequest(BaseModel):
    asset_in: str
    asset_out: str
    amount_in: str
    slippage_bps: int = 50
    recipient: Optional[str] = None

class ResolveApprovalRequest(BaseModel):
    approved: bool
    resolved_by: str = "operator"

class TerminalCommandRequest(BaseModel):
    command: str

class ClaimBoardRequest(BaseModel):
    board_id: str
    ip_address: str = "192.168.55.1"
    near_account: Optional[str] = None

class RegistryProposalRequest(BaseModel):
    board_id: str
    hardware_type: str = "NVIDIA Jetson Edge Node"
    endpoint: str = ""
    operator_nonce: Optional[str] = None

class RegistryPublishRequest(BaseModel):
    declaration: Dict[str, Any]
    station_signature: str
    station_pubkey: str
    operator_signature: str
    operator_pubkey: str

class SubmitPeerTaskRequest(BaseModel):
    client_agent: str
    service_type: str
    payment_tx_hash: str
    params: Dict[str, Any] = {}

class ResolveDIDRequest(BaseModel):
    did_or_account: str

class WriteFileRequest(BaseModel):
    path: str
    content: str

class BrowserActionRequest(BaseModel):
    action: str
    url: Optional[str] = None
    selector: Optional[str] = None
    text: Optional[str] = None

class EnqueueJobRequest(BaseModel):
    name: str
    kind: str = "task"
    details: str = ""
    command: str
    port: Optional[int] = None

class SaveMemoryRequest(BaseModel):
    content: str

# -------------------------------------------------------------
# System & Telemetry Routes
# -------------------------------------------------------------
@app.get("/health")
@app.get("/v1/health")
async def health():
    return {
        "status": "healthy",
        "service": "NearDesk API",
        "version": "0.2.0",
        "board_id": identity.board_id(),
        "llm_mode": settings.LLM_MODE,
        "near_network": settings.NEAR_NETWORK,
        "jetson_detected": telemetry_collector.is_jetson,
        "board_type": telemetry_collector.get_board_info().get("hardware_model"),
        "fencing": "FunctionCall Key Enforced"
    }

@app.get("/v1/board/capabilities")
async def board_capabilities(session: Dict[str, Any] = Depends(require_session)):
    """What this board offers beyond the basics (a local model, automatic routing): the desk shows only these."""
    from app.board import capabilities
    return await capabilities.report()

@app.get("/v1/telemetry")
async def get_telemetry(session: Dict[str, Any] = Depends(require_session)):
    """Live CPU, GPU, RAM, temperature, power telemetry."""
    return telemetry_collector.get_metrics()

@app.get("/v1/board/info")
async def get_board_info(session: Dict[str, Any] = Depends(require_session)):
    """Hardware platform, Jetson Tegra model, kernel architecture, uptime."""
    return telemetry_collector.get_board_info()

@app.get("/v1/board/health")
async def get_board_health(session: Dict[str, Any] = Depends(require_session)):
    """Deep hardware health (multi-core CPU, swap, thermals, power mode)."""
    return telemetry_collector.get_board_health()

@app.get("/v1/board/processes")
async def get_board_processes(limit: int = 15, session: Dict[str, Any] = Depends(require_session)):
    """List of active running processes on the edge station."""
    return telemetry_collector.get_processes(limit=limit)

# ---------------------------------------------------------------------------
# Cloud link. Setup is the only local part: pair once (a code claimed from the
# signed-in desk); afterwards the board only dials OUT to the cloud relay.
# These endpoints refuse anything that arrived through the relay.
# ---------------------------------------------------------------------------
@app.get("/v1/setup/cloud")
async def cloud_link_status(request: Request):
    """Where the board stands: unpaired, pairing (with its code), offline or online."""
    require_local(request)
    return cloud_link.status()


@app.post("/v1/setup/cloud/pair")
async def cloud_link_pair(request: Request):
    """Start pairing: returns the short code to claim from the signed-in desk."""
    require_local(request)
    return await cloud_link.start_pairing()


@app.delete("/v1/setup/cloud")
async def cloud_link_unlink(request: Request, session: Dict[str, Any] = Depends(require_setup_session)):
    """Owner: forget this board's cloud identity (to pair it again)."""
    require_local(request)
    await cloud_link.unlink()
    return cloud_link.status()


@app.on_event("startup")
async def _start_cloud_link() -> None:
    app.state.cloud_link_task = asyncio.create_task(cloud_link.run())

    async def warm_local_model() -> None:
        """Load the local model into memory now, so the first message does not wait for it (minutes when cold)."""
        from app.near_ai import local as local_llm

        try:
            if (await local_llm.status(force=True))["available"]:
                await local_llm.chat([{"role": "user", "content": "hi"}], max_tokens=1)
        except Exception:
            pass

    app.state.warm_task = asyncio.create_task(warm_local_model())


@app.on_event("shutdown")
async def _stop_cloud_link() -> None:
    task = getattr(app.state, "cloud_link_task", None)
    if task:
        task.cancel()


# AI budget and credits are not served by this board: the cloud (apps/cloud) is the
# only ledger. The web app reaches it directly at /v1/budget*.

@app.get("/v1/edge/files")
async def list_files_endpoint(path: str = Query(default="."), session: Dict[str, Any] = Depends(require_session)):
    """List files and folders in the operator workspace."""
    return fs_list(path)

@app.get("/v1/edge/files/read")
async def read_file_endpoint(path: str = Query(...), session: Dict[str, Any] = Depends(require_session)):
    """Read file content under desk root."""
    res = fs_read(path)
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=res.get("error", "File not found"))
    return res

@app.post("/v1/edge/files/write")
async def write_file_endpoint(req: WriteFileRequest, session: Dict[str, Any] = Depends(require_owner)):
    """Write content to workspace file (owner only)."""
    return fs_write(req.path, req.content)


class PathRequest(BaseModel):
    path: str

class RenameRequest(BaseModel):
    path: str
    new_name: str

class UploadRequest(BaseModel):
    path: str
    content_base64: str

@app.post("/v1/edge/files/mkdir")
async def files_mkdir(req: PathRequest, session: Dict[str, Any] = Depends(require_owner)):
    res = fs_mkdir(req.path)
    if not res.get("ok"):
        raise HTTPException(status_code=422, detail=res.get("error"))
    return res

@app.post("/v1/edge/files/delete")
async def files_delete(req: PathRequest, session: Dict[str, Any] = Depends(require_owner)):
    """Operator-only (the agent has no delete tool)."""
    res = fs_delete(req.path)
    if not res.get("ok"):
        raise HTTPException(status_code=422, detail=res.get("error"))
    return res

@app.post("/v1/edge/files/rename")
async def files_rename(req: RenameRequest, session: Dict[str, Any] = Depends(require_owner)):
    res = fs_rename(req.path, req.new_name)
    if not res.get("ok"):
        raise HTTPException(status_code=422, detail=res.get("error"))
    return res

@app.post("/v1/edge/files/upload")
async def files_upload(req: UploadRequest, session: Dict[str, Any] = Depends(require_owner)):
    import base64, binascii
    try:
        raw = base64.b64decode(req.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=422, detail="content_base64 is not valid base64")
    res = fs_upload(req.path, raw)
    if not res.get("ok"):
        raise HTTPException(status_code=422, detail=res.get("error"))
    return res


@app.get("/v1/edge/preview/{port}")
@app.get("/v1/edge/preview/{port}/{path:path}")
async def service_preview(port: int, request: Request, path: str = "", session: Dict[str, Any] = Depends(require_session)):
    """
    Read-only view of a web page one of the board's own jobs is serving, carried through the relay.
    Only ports of RUNNING jobs that declared a port can be reached (never the board's own API or any other
    local service), GET only, size-capped.
    """
    import httpx

    allowed = {j["port"] for j in jobs_manager.list_jobs() if j.get("status") == "running" and j.get("port")}
    if port not in allowed:
        raise HTTPException(status_code=404, detail="No running job serves that port.")
    url = f"http://127.0.0.1:{port}/{path}"
    if request.url.query:
        url += "?" + request.url.query
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            upstream = await client.get(url, headers={"accept": request.headers.get("accept", "*/*")})
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"The service did not answer: {exc}")
    body = upstream.content
    if len(body) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="The page is larger than the 5 MB preview limit.")
    # Served through the desk origin via the relay: sandbox so a job that returns
    # text/html cannot run scripts with the operator's cookie context.
    return Response(
        content=body,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/octet-stream"),
        headers={
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "SAMEORIGIN",
        },
    )

# -------------------------------------------------------------
# Machine: Headless Browser Automation Routes
# -------------------------------------------------------------
@app.get("/v1/browser/status")
async def browser_status(session: Dict[str, Any] = Depends(require_session)):
    """Get active headless Chromium state."""
    return browser_runtime.get_status()

@app.post("/v1/browser/action")
async def browser_action(req: BrowserActionRequest, session: Dict[str, Any] = Depends(require_session)):
    """Execute navigation or interaction in headless Chromium on the board."""
    return await browser_runtime.execute_action(
        action=req.action,
        url=req.url,
        selector=req.selector,
        text=req.text
    )

@app.get("/v1/browser/preview")
async def browser_preview(session: Dict[str, Any] = Depends(require_session)):
    """Get latest browser screenshot image."""
    img_bytes = browser_runtime.get_preview_image()
    if img_bytes:
        return Response(content=img_bytes, media_type="image/png")
    # Return 1x1 png if no screenshot available yet
    return Response(content=b"", media_type="image/png")

# -------------------------------------------------------------
# Machine: Background Jobs Supervisor Routes
# -------------------------------------------------------------
@app.get("/v1/jobs")
async def list_jobs(session: Dict[str, Any] = Depends(require_session)):
    """List durable background jobs and system daemons on the board."""
    return {"jobs": jobs_manager.list_jobs()}

@app.post("/v1/jobs/enqueue")
async def enqueue_job(req: EnqueueJobRequest, session: Dict[str, Any] = Depends(require_session)):
    """Ask to run a command as a background job. It starts only after the operator approves it."""
    return propose_job(req.name, req.kind, req.command, req.details, req.port, session.get("sub"))

@app.get("/v1/jobs/{job_id}/logs")
async def job_logs(job_id: str, tail: int = 8000, session: Dict[str, Any] = Depends(require_session)):
    text = jobs_manager.logs(job_id, tail)
    if text is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "logs": text}

@app.post("/v1/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, session: Dict[str, Any] = Depends(require_owner)):
    """Stop a running edge daemon or task (owner only)."""
    ok = jobs_manager.cancel_job(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"ok": True, "job_id": job_id, "status": "stopped"}

# -------------------------------------------------------------
# Library & Memory Routes
# -------------------------------------------------------------
@app.get("/v1/memory")
async def get_memory(session: Dict[str, Any] = Depends(require_session)):
    """Retrieve persistent sovereign memory for the operator agent."""
    return memory_manager.get_memory()

@app.post("/v1/memory")
async def save_memory(req: SaveMemoryRequest, session: Dict[str, Any] = Depends(require_owner)):
    """Save persistent instructions and operator preferences (owner only)."""
    return memory_manager.save_memory(req.content)

# -------------------------------------------------------------
# NEAR Protocol & Sovereign Agent Routes
# -------------------------------------------------------------
@app.get("/v1/near/attestation")
async def get_attestation(request: Request, tier: str = "light", session: Dict[str, Any] = Depends(require_session)):
    """TEE verdict for a tier's model, verified by the cloud with a fresh nonce (not just fetched)."""
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or None
    return await cloud_gateway.attestation(token, tier)

@app.get("/v1/near/models")
async def list_models():
    """List open-weight TEE models on NEAR AI Cloud."""
    return await near_ai_client.get_models()

@app.post("/v1/near/derive")
async def derive_address(req: DeriveAddressRequest, session: Dict[str, Any] = Depends(require_session)):
    """Derive Bitcoin, Ethereum, Solana, or Base address via NEAR Chain Signatures."""
    res = await chain_signatures.derive_address(
        chain=req.chain,
        derivation_path=req.derivation_path,
        custom_account_id=req.account_id
    )
    if res.get("error"):
        raise HTTPException(status_code=502, detail=res["error"])
    return res

@app.post("/v1/near/intents/quote")
async def intent_quote(req: IntentQuoteRequest, session: Dict[str, Any] = Depends(require_session)):
    """Live swap quote from the NEAR Intents 1Click solver network."""
    try:
        return await near_intents.get_quote(
            asset_in=req.asset_in,
            asset_out=req.asset_out,
            amount_in=req.amount_in,
            slippage_tolerance_bps=req.slippage_bps,
            recipient=req.recipient or None,
        )
    except IntentsError as exc:
        # The solver network is the only source of prices: no simulated quote.
        raise HTTPException(status_code=502, detail=str(exc))

@app.post("/v1/near/intents/prepare")
async def intent_prepare(req: IntentPrepareRequest, session: Dict[str, Any] = Depends(require_session)):
    """Prepare a cross-chain swap intent and put it behind the operator gate."""
    try:
        return await request_swap_approval(
            req.asset_in, req.asset_out, req.amount_in, req.recipient or "", req.slippage_bps, session.get("sub")
        )
    except IntentsError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


def _swap_row(req) -> Dict[str, Any]:
    p = req.payload or {}
    result = p.get("execution_result") or {}
    deposit = p.get("deposit") or {}
    return {
        "id": req.id, "title": req.title, "approval": req.status, "created_at": req.created_at, "resolved_at": req.resolved_at,
        "asset_in": p.get("asset_in"), "asset_out": p.get("asset_out"), "amount_in": p.get("amount_in"),
        "expected_out": deposit.get("expected_out") or p.get("expected_out"), "min_out": deposit.get("min_amount_out") or p.get("min_amount_out"),
        "recipient": deposit.get("recipient") or p.get("recipient"),
        "execution": {k: result.get(k) for k in ("status", "code", "output", "tx_hash", "explorer_url", "notice")},
        "deposit_address": deposit.get("deposit_address") or result.get("deposit_address"),
    }

@app.get("/v1/near/intents/swaps")
async def intent_swaps(session: Dict[str, Any] = Depends(require_owner)):
    """The swaps this board was asked to do, newest first, with how far each got."""
    rows = [_swap_row(r) for r in approval_manager._requests.values() if r.action_type == "intent_swap"]
    return {"swaps": sorted(rows, key=lambda r: r["created_at"], reverse=True)[:20]}

@app.get("/v1/near/intents/swaps/{approval_id}/status")
async def intent_swap_status(approval_id: str, session: Dict[str, Any] = Depends(require_owner)):
    """Where the solver network says this swap is (1Click status of its deposit address)."""
    req = approval_manager.get_by_id(approval_id)
    if not req or req.action_type != "intent_swap":
        raise HTTPException(status_code=404, detail="Swap not found")
    row = _swap_row(req)
    if not row["deposit_address"]:
        return {**row, "settlement": None, "note": "No deposit address yet: the swap has not been approved and funded."}
    try:
        live = await near_intents.status(row["deposit_address"])
    except IntentsError as exc:
        return {**row, "settlement": None, "note": f"1Click could not be read: {exc}"}
    details = live.get("swapDetails") or {}
    return {**row, "settlement": {"status": live.get("status"), "updated_at": live.get("updatedAt"), "amount_out": details.get("amountOutFormatted"), "destination_tx": [t.get("hash") for t in (details.get("destinationChainTxHashes") or [])]}}

@app.get("/v1/near/account")
async def get_near_account(session: Dict[str, Any] = Depends(require_session)):
    """Live on-chain account status (balance, implicit account, funding help)."""
    return await near_onchain.get_account_status()

@app.post("/v1/near/account/broadcast_test")
async def broadcast_test(session: Dict[str, Any] = Depends(require_owner)):
    """Broadcast an on-chain action or verify current testnet credentials."""
    return await near_onchain.broadcast_onchain_audit_action(
        action_title="Manual Operator On-Chain Ping",
        payload_hash="0xpingtest"
    )

@app.get("/v1/near/fencing")
async def get_fencing(session: Dict[str, Any] = Depends(require_session)):
    """The access keys the board's accounts really have on chain (what each key could do)."""
    return await key_report()

@app.get("/v1/near/audit")
async def get_audit_trail(session: Dict[str, Any] = Depends(require_session)):
    """Immutable on-chain verifiable audit log of all approved hardware & financial operations."""
    return audit_trail.get_entries()

@app.get("/v1/near/agent/profile")
async def get_agent_profile(session: Dict[str, Any] = Depends(require_session)):
    """NEAR Agent Registry & DID identity profile."""
    return agent_identity.get_agent_profile()

@app.get("/v1/near/agent/did")
async def get_agent_did_document(session: Dict[str, Any] = Depends(require_session)):
    """W3C-compliant DID Document (did:near:<account_id>) for this autonomous agent."""
    for chain in ("ethereum", "solana", "bitcoin"):
        await chain_signatures.derive_address(chain, "1")  # fills the cache with the real derived addresses
    return agent_did.generate_did_document()

@app.get("/v1/near/agent/credential")
async def get_agent_verifiable_credential(session: Dict[str, Any] = Depends(require_session)):
    """W3C-compliant Verifiable Credential signed with node's Ed25519 key."""
    return agent_did.generate_signed_verifiable_credential()


@app.get("/v1/near/agent/did/verify")
async def verify_did_anchor(session: Dict[str, Any] = Depends(require_session)):
    """
    Is this board's DID really tied to its owner's wallet? Re-checked from the chain alone: the
    registry contract's registration, the board's own signature, the owner's NEP-413 signature and
    that the owner's key is theirs. Nothing here is taken on the board's word.
    """
    from app.near_agent.did_verify import verify_board
    from app.board.keys import board_key
    from app.board import identity as board_identity

    owner = (pairing_manager.get_status().get("near_owner") or "").strip()
    result = await verify_board(owner, board_key.account_id, board_key.public_b58)
    result["did"] = board_key.did
    return result

@app.post("/v1/near/agent/did/resolve")
async def resolve_did(req: ResolveDIDRequest, session: Dict[str, Any] = Depends(require_session)):
    """Resolve any did:near:<account> on-chain using NEAR RPC access keys."""
    return await agent_did.resolve_did_onchain(req.did_or_account)

@app.get("/v1/near/agent/economy")
async def get_agent_economy(session: Dict[str, Any] = Depends(require_session)):
    """Earnings, fulfilled tasks, and active services in the NEAR Agent Economy."""
    return agent_economy.get_economy_metrics()

# Peer-task RPC lookups are paid with a NEAR tx, but each attempt still hits RPC.
# Bound unauthenticated flooders without requiring a desk session.
_PEER_TASK_HITS: Dict[str, list] = {}
_PEER_TASK_LIMIT = 20
_PEER_TASK_WINDOW_SEC = 60.0


def _peer_task_rate_limit(request: Request) -> None:
    import time as _time

    ip = (request.client.host if request.client else "") or "unknown"
    now = _time.time()
    bucket = [t for t in _PEER_TASK_HITS.get(ip, []) if now - t < _PEER_TASK_WINDOW_SEC]
    if len(bucket) >= _PEER_TASK_LIMIT:
        raise HTTPException(status_code=429, detail="Too many peer-task attempts. Slow down.")
    bucket.append(now)
    _PEER_TASK_HITS[ip] = bucket
    # Opportunistic prune so the map cannot grow without bound.
    if len(_PEER_TASK_HITS) > 500:
        stale = [k for k, v in _PEER_TASK_HITS.items() if not v or now - v[-1] >= _PEER_TASK_WINDOW_SEC]
        for k in stale:
            _PEER_TASK_HITS.pop(k, None)


@app.post("/v1/near/agent/task")
async def submit_peer_task(req: SubmitPeerTaskRequest, request: Request):
    """
    A peer agent buys a service. The payment is the credential: it must be a real NEAR transfer from
    `client_agent` to this board that the chain confirms, and it buys one job, once.
    """
    from app.near_agent.services import PaymentError

    _peer_task_rate_limit(request)
    try:
        return await agent_economy.submit_task(
            client_agent=req.client_agent.strip(),
            service_type=req.service_type,
            payment_tx_hash=req.payment_tx_hash.strip(),
            params=req.params,
        )
    except PaymentError as exc:
        raise HTTPException(status_code=402, detail=str(exc))

# -------------------------------------------------------------
# Chat & Approval Gates
# -------------------------------------------------------------
@app.post("/v1/chat")
async def chat(
    req: ChatRequest,
    session: Dict[str, Any] = Depends(require_session),
    authorization: Optional[str] = Header(default=None),
):
    """Chat with Nova, the NearDesk Sovereign Operator."""
    return await chat_engine.process_message(
        messages=req.messages,
        history=req.history,
        model_tier=req.tier,
        session_token=authorization.split(" ", 1)[1].strip() if authorization else None,
    )


# -------------------------------------------------------------
# Chat sessions: persistent conversations, detached turns, polled progress
# -------------------------------------------------------------
class SessionMessageRequest(BaseModel):
    content: str
    tier: Optional[str] = None

class SessionDeleteRequest(BaseModel):
    ids: List[str]

class SessionRenameRequest(BaseModel):
    title: str

def _bearer(authorization: Optional[str]) -> Optional[str]:
    return authorization.split(" ", 1)[1].strip() if authorization and " " in authorization else None

@app.get("/v1/chat/sessions")
async def chat_sessions_list(session: Dict[str, Any] = Depends(require_session)):
    return {"sessions": chat_sessions.list_sessions(session.get("sub"))}

@app.post("/v1/chat/sessions")
async def chat_sessions_create(session: Dict[str, Any] = Depends(require_session)):
    return chat_sessions.create(session.get("sub"))

@app.get("/v1/chat/sessions/{sid}")
async def chat_sessions_get(sid: str, session: Dict[str, Any] = Depends(require_session)):
    found = chat_sessions.get(session.get("sub"), sid)
    if not found:
        raise HTTPException(status_code=404, detail="Chat not found")
    found["running_turn"] = chat_turns.running_turn(session.get("sub"), sid)
    return found

@app.post("/v1/chat/sessions/delete")
async def chat_sessions_delete(req: SessionDeleteRequest, session: Dict[str, Any] = Depends(require_session)):
    return {"deleted": chat_sessions.delete(session.get("sub"), req.ids[:100])}

@app.post("/v1/chat/sessions/{sid}/rename")
async def chat_sessions_rename(sid: str, req: SessionRenameRequest, session: Dict[str, Any] = Depends(require_session)):
    if not chat_sessions.rename(session.get("sub"), sid, req.title):
        raise HTTPException(status_code=404, detail="Chat not found")
    return {"ok": True}

@app.post("/v1/chat/sessions/{sid}/messages")
async def chat_sessions_send(
    sid: str,
    req: SessionMessageRequest,
    session: Dict[str, Any] = Depends(require_session),
    authorization: Optional[str] = Header(default=None),
):
    """Start a turn and return at once. The board keeps working if the browser goes away."""
    text = req.content.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Message is empty")
    if len(text) > 8000:
        raise HTTPException(status_code=413, detail="Message is too long (8000 characters max)")
    if not chat_sessions.get(session.get("sub"), sid):
        raise HTTPException(status_code=404, detail="Chat not found")
    started = chat_turns.start(session.get("sub"), sid, text, req.tier, _bearer(authorization))
    if not started.get("ok"):
        raise HTTPException(status_code=409, detail=started["error"])
    return started

@app.get("/v1/chat/turns/{turn_id}/events")
async def chat_turn_events(turn_id: str, after: int = 0, session: Dict[str, Any] = Depends(require_session)):
    found = chat_turns.events(session.get("sub"), turn_id, max(0, after))
    if not found:
        raise HTTPException(status_code=404, detail="Turn not found")
    return found


@app.get("/v1/ops/events")
async def ops_events(limit: int = 50, kind: Optional[str] = None, failures: bool = False, session: Dict[str, Any] = Depends(require_session)):
    """What this board did recently (chat turns with tokens and cost, approvals, jobs, failures)."""
    from app.ops import ring
    return {"events": ring.recent(min(max(limit, 1), 300), kind, failures)}

# -------------------------------------------------------------
# Verification, deploy recipes and research (all start as operator-approved jobs or chats)
# -------------------------------------------------------------
class ChecksRequest(BaseModel):
    repeat: int = 1

class ResearchRequest(BaseModel):
    topic: str
    tier: Optional[str] = "smart"

def _runner_cmd(*args: str) -> str:
    import shlex, sys as _sys
    from pathlib import Path as _P
    api_dir = _P(__file__).resolve().parent.parent
    return f"PYTHONPATH={shlex.quote(str(api_dir))} {shlex.quote(_sys.executable)} -m app.jobs.runner " + " ".join(shlex.quote(a) for a in args)

@app.get("/v1/jobs/checks/plan")
async def checks_plan(session: Dict[str, Any] = Depends(require_session)):
    """What a verification run would execute here (only what the project declares and is installed)."""
    from app.jobs.runner import detect_checks
    from app.edge.files import DESK_ROOT
    return {"checks": [{"label": l, "command": c, "is_test_suite": t} for l, c, t in detect_checks(DESK_ROOT)]}

@app.post("/v1/jobs/checks")
async def run_checks_job(req: ChecksRequest, session: Dict[str, Any] = Depends(require_session)):
    from app.jobs.runner import detect_checks
    from app.edge.files import DESK_ROOT
    plan = detect_checks(DESK_ROOT)
    if not plan:
        raise HTTPException(status_code=404, detail="No checks found: the workspace declares no installed linter, type checker, test suite or audit.")
    repeat = max(1, min(req.repeat, 10))
    return propose_job(f"Checks x{repeat}" if repeat > 1 else "Checks", "check", _runner_cmd("checks", "--repeat", str(repeat)),
                       "Runs: " + "; ".join(c for _l, c, _t in plan), None, session.get("sub"))

@app.get("/v1/jobs/recipes")
async def list_recipes(session: Dict[str, Any] = Depends(require_session)):
    from app.jobs.runner import load_recipes
    from app.edge.files import DESK_ROOT
    return {"recipes": [{"name": n, **{k: r.get(k) for k in ("steps", "verify", "rollback")}} for n, r in load_recipes(DESK_ROOT).items() if isinstance(r, dict)]}

@app.post("/v1/jobs/recipes/{name}/run")
async def run_recipe_job(name: str, session: Dict[str, Any] = Depends(require_session)):
    from app.jobs.runner import load_recipes
    from app.edge.files import DESK_ROOT
    recipe = load_recipes(DESK_ROOT).get(name)
    if not isinstance(recipe, dict):
        raise HTTPException(status_code=404, detail="No such recipe in .desk/recipes.json")
    cmds = [*recipe.get("steps", []), *(["verify: " + str(recipe["verify"])] if recipe.get("verify") else []), *(["on failure: " + str(c) for c in recipe.get("rollback", [])])]
    return propose_job(f"Deploy {name}", "deploy", _runner_cmd("recipe", name), "Runs: " + "; ".join(map(str, cmds)), None, session.get("sub"))

@app.post("/v1/jobs/research")
async def start_research(req: ResearchRequest, session: Dict[str, Any] = Depends(require_session), authorization: Optional[str] = Header(default=None)):
    """A background research agent: its own chat that searches several angles, reads sources and writes a brief."""
    topic = req.topic.strip()[:300]
    if not topic:
        raise HTTPException(status_code=422, detail="Give a topic")
    sess = chat_sessions.create(session.get("sub"), f"Research: {topic[:50]}")
    from app.chat.desk_tools import allow_new_files
    allow_new_files(sess["id"])
    prompt = (
        f"Research this topic and write a brief: {topic}. "
        "Budget: at most 4 web_search calls and 4 browser_open calls in total, then WRITE. "
        "Method: (1) call work_note with the 3 angles you will cover; (2) web_search each angle once; "
        "(3) open only the best sources with browser_open and read them; (4) write the brief with write_file to "
        "research/<short-slug>.md (a NEW file, under 5000 characters; use append=true for a second part if needed): a title, a 5-8 line summary, "
        "then one section per angle with the key facts and the source URLs. Cite only what you actually read. "
        "(5) Finish by telling me the file path and the three most important findings."
    )
    started = chat_turns.start(session.get("sub"), sess["id"], prompt, req.tier, _bearer(authorization), max_steps=16)
    return {"session_id": sess["id"], **started}

@app.get("/v1/approvals")
async def list_pending_approvals(session: Dict[str, Any] = Depends(require_owner)):
    """List pending actions waiting for operator approval (owner only)."""
    return approval_manager.get_pending()

@app.post("/v1/approvals/{request_id}/resolve")
async def resolve_approval(
    request_id: str,
    req: ResolveApprovalRequest,
    session: Dict[str, Any] = Depends(require_owner),
):
    """Approve or reject a high-risk operation (shell command, chain signature, transfer)."""
    # The approver is the verified operator carried by the session,
    # never a string the browser can choose.
    actor = (session.get("sub") or "").strip()
    if not actor:
        raise HTTPException(status_code=401, detail="Session has no operator identity.")
    resolved = approval_manager.resolve(
        request_id=request_id,
        approved=req.approved,
        resolved_by=actor,
    )
    if not resolved:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if req.approved and resolved.action_type == "intent_swap":
        # One approval, one swap: the board signs the deposit with its own wallet (or says why it did not).
        await execute_approved_swap(resolved)
    return resolved

@app.get("/v1/near/wallet")
async def board_wallet(session: Dict[str, Any] = Depends(require_session)):
    """The board's own mainnet wallet: where to fund it, what it holds, the per-swap cap."""
    return await wallet_status()

@app.post("/v1/board/terminal")
async def submit_terminal_command(req: TerminalCommandRequest, session: Dict[str, Any] = Depends(require_session)):
    """Submit a command to the terminal. Triggers an Approval Gate before executing."""
    approval = approval_manager.create_request(
        action_type="shell_execution",
        title=f"Terminal: {req.command[:35]}",
        description=f"Direct terminal execution requested: `{req.command}`",
        payload={"command": req.command, "requested_by": session.get("sub")},
        risk_level="high"
    )
    return {
        "requires_approval": True,
        "approval_id": approval.id,
        "status": "pending_operator_approval",
        "command": req.command
    }

# -------------------------------------------------------------
# WebSocket Relay & Jetson Board Pairing Endpoints
# -------------------------------------------------------------
@app.websocket("/v1/agent/ws")
async def agent_websocket(websocket: WebSocket, board_id: Optional[str] = None):
    """Bidirectional WebSocket connection for remote Jetson edge nodes."""
    # A node that does not announce itself is this very board.
    board_id = (board_id or identity.board_id()).strip()
    await board_ws_manager.register_board(board_id, websocket)
    try:
        while True:
            raw_data = await websocket.receive_text()
            try:
                data = json.loads(raw_data)
                msg_type = data.get("type")
                if msg_type == "telemetry_frame":
                    board_ws_manager.update_telemetry(board_id, data)
                elif msg_type == "command_result":
                    cmd_id = data.get("cmd_id")
                    output = data.get("output", {})
                    board_ws_manager.resolve_command(cmd_id, output)
            except Exception:
                pass
    except WebSocketDisconnect:
        board_ws_manager.unregister_board(board_id)

@app.get("/setup")
@app.get("/v1/pair/status")
async def get_pairing_status():
    """Current hardware pairing state of the station."""
    return pairing_manager.get_status()

@app.get("/v1/pair/discover")
async def discover_nodes():
    """Scan USB Gadget link (192.168.55.1) and LAN for connectable Jetson hardware."""
    return await pairing_manager.discover_nodes()

@app.post("/setup")
@app.post("/v1/pair/claim")
async def claim_board(req: ClaimBoardRequest, session: Dict[str, Any] = Depends(require_setup_session)):
    """
    Claim and provision a physical Jetson board with the operator's NEAR DID.

    Any verified operator may enroll a board that nobody owns yet (that is how
    a new operator gets its first hardware). A board that already belongs to
    another operator is never taken over (require_setup_session).
    """
    current_owner = pairing_manager.find_board_owner(req.board_id)
    operator = session.get("sub") or ""
    if current_owner and current_owner != operator.lower():
        raise HTTPException(
            status_code=403,
            detail=f"Board {req.board_id} is already registered by another operator.",
        )
    # Never fall through to a hardcoded account — that orphans the board.
    near_acc = (operator or req.near_account or settings.NEAR_ACCOUNT_ID or "").strip()
    if not near_acc:
        raise HTTPException(status_code=422, detail="Operator account required to claim a board.")
    return pairing_manager.claim_board(
        board_id=req.board_id,
        ip_address=req.ip_address,
        near_account=near_acc
    )

def _require_board_owner(operator: str) -> None:
    """
    Registering a board in the contract replaces its previous owner, so only the board's owner may
    do it. (An unowned board can still be registered by whoever claims it first, as in setup.)
    """
    owner = (pairing_manager.get_status().get("near_owner") or "").strip().lower()
    if owner and owner != (operator or "").strip().lower():
        raise HTTPException(status_code=403, detail="Only this board's owner can register it on chain.")


@app.post("/v1/registry/proposal")
async def registry_proposal(
    req: RegistryProposalRequest, session: Dict[str, Any] = Depends(require_session)
):
    """
    Prepare a hardware registration.

    The station builds the declaration and signs it with its own key. The
    operator still has to sign the very same bytes with the wallet: until then
    this is a proposal, not a registration, and nothing is written on chain.
    """
    operator = session.get("sub") or ""
    _require_board_owner(operator)
    nonce = req.operator_nonce or os.urandom(32).hex()
    proposal = registry_chain.build_proposal(
        owner=operator,
        board_id=req.board_id,
        hardware_type=req.hardware_type,
        endpoint=req.endpoint,
        operator_nonce=nonce,
    )
    return proposal

@app.post("/v1/registry/publish")
async def registry_publish(
    req: RegistryPublishRequest, session: Dict[str, Any] = Depends(require_session)
):
    """
    Publish a hardware registration in the contract.

    The station sends the transaction (so the chain proves which station
    declared the board) and the contract checks the operator's NEP-413
    signature before storing anything.
    """
    operator = session.get("sub") or ""
    _require_board_owner(operator)
    declaration = req.declaration or {}
    if declaration.get("owner") != operator:
        raise HTTPException(
            status_code=403,
            detail="The declaration does not belong to this operator.",
        )

    result = await registry_chain.publish_registration(
        proposal={
            "declaration": declaration,
            "station_signature": req.station_signature,
            "station_pubkey": req.station_pubkey,
        },
        operator_signature=req.operator_signature,
        operator_pubkey=req.operator_pubkey,
    )

    if not result.get("ok"):
        status = 401 if result.get("error") == "INVALID_SIGNATURE" else 502
        raise HTTPException(status_code=status, detail=result.get("detail") or result.get("error"))

    return result

@app.get("/v1/fleet/registry")
async def get_fleet_registry(session: Dict[str, Any] = Depends(require_session)):
    """
    The operator's hardware registry.

    Empty registry = the operator has no boards yet: the desk is usable, but
    there is no hardware to drive until one is paired. Live connections are
    reported separately: a board being online is a device thread, not
    ownership.
    """
    operator = session.get("sub") or ""
    boards = pairing_manager.get_registry(operator)
    connected = board_ws_manager.get_connected_boards()
    connected_ids = {b.get("board_id") for b in connected}
    for entry in boards:
        entry["connected"] = entry.get("board_id") in connected_ids
        entry["declaration_verified"] = pairing_manager.verify_declaration(entry)
    return {
        "operator": operator,
        "role": session.get("role"),
        "boards": boards,
        "count": len(boards),
        "connected_boards": connected,
    }

@app.get("/v1/agent/remote_nodes")
async def list_remote_nodes(session: Dict[str, Any] = Depends(require_session)):
    """List active live WebSocket connected Jetson boards."""
    return board_ws_manager.get_connected_boards()

class WebRTCOfferRequest(BaseModel):
    sdp: str
    type: str
    near_account: Optional[str] = None
    signature: Optional[str] = None

class AuthChallengeRequest(BaseModel):
    account_id: str

class AuthVerifyRequest(BaseModel):
    account_id: str
    public_key: str
    signature: str
    nonce: str
    network: Optional[str] = None  # ignored: board uses its own NEAR_NETWORK
    # NEP-413 material required. Strict NEP-413 only — no raw-signature fallback.
    sign_nonce: Optional[str] = None
    recipient: Optional[str] = None

@app.post("/v1/auth/challenge")
async def create_auth_challenge(req: AuthChallengeRequest, request: Request):
    """Generate a cryptographic timestamped challenge for the operator's NEAR wallet."""
    _peer_task_rate_limit(request)
    return near_auth_manager.generate_challenge(req.account_id)

@app.post("/v1/auth/verify")
async def verify_auth_signature(req: AuthVerifyRequest):
    """Verify NEAR Ed25519 signature against on-chain public keys."""
    # Network is the board's own binding, never a client-chosen RPC target.
    from app.config import settings as _settings
    res = await near_auth_manager.verify_signature(
        account_id=req.account_id,
        public_key=req.public_key,
        signature=req.signature,
        nonce=req.nonce,
        network=_settings.NEAR_NETWORK,
        sign_nonce=req.sign_nonce,
        recipient=req.recipient
    )
    if not res.get("verified"):
        raise HTTPException(
            status_code=401,
            detail=res.get("error", "Cryptographic verification failed")
        )
    return res

@app.get("/v1/webrtc/ice_servers")
async def get_ice_servers():
    """Public STUN servers for direct P2P NAT Traversal."""
    return {
        "ice_servers": [
            {"urls": "stun:stun.l.google.com:19302"},
            {"urls": "stun:stun1.l.google.com:19302"},
            {"urls": "stun:stun2.l.google.com:19302"},
        ]
    }

@app.post("/v1/webrtc/offer")
async def handle_webrtc_offer(req: WebRTCOfferRequest, session: Dict[str, Any] = Depends(require_session)):
    """Establish direct P2P WebRTC DataChannel session (optional LAN accel)."""
    return await webrtc_manager.handle_offer(
        sdp=req.sdp,
        sdp_type=req.type,
        near_account=session.get("sub") or req.near_account
    )

