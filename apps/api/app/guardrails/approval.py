import uuid
from app.guardrails.policy import check_command
import time
import logging
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger("neardesk.guardrails")

class ApprovalRequest(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    action_type: str  # "shell_execution", "file_modification", "chain_signature", "intent_swap"
    title: str
    description: str
    payload: Dict[str, Any]
    risk_level: str = "medium"  # "low", "medium", "critical"
    created_at: float = Field(default_factory=time.time)
    status: str = "pending"  # "pending", "approved", "rejected"
    resolved_at: Optional[float] = None
    resolved_by: Optional[str] = None

class ApprovalManager:
    """Human-in-the-loop approval gate for high-risk operations on NearDesk."""
    
    def __init__(self):
        self._requests: Dict[str, ApprovalRequest] = {}

    def create_request(
        self,
        action_type: str,
        title: str,
        description: str,
        payload: Dict[str, Any],
        risk_level: str = "medium"
    ) -> ApprovalRequest:
        req = ApprovalRequest(
            action_type=action_type,
            title=title,
            description=description,
            payload=payload,
            risk_level=risk_level
        )
        self._requests[req.id] = req
        logger.warning(f"GUARDRAIL: New approval gate triggered [{req.id}] - {title} ({risk_level})")
        return req

    def get_pending(self) -> List[ApprovalRequest]:
        return [r for r in self._requests.values() if r.status == "pending"]

    def get_by_id(self, request_id: str) -> Optional[ApprovalRequest]:
        return self._requests.get(request_id)

    def resolve(self, request_id: str, approved: bool, resolved_by: str = "operator") -> Optional[ApprovalRequest]:
        req = self._requests.get(request_id)
        if not req:
            return None
        # Idempotent: a second click / concurrent resolve must not re-run shell or swap.
        if req.status != "pending":
            return req

        req.status = "approved" if approved else "rejected"
        req.resolved_at = time.time()
        req.resolved_by = resolved_by
        logger.info(f"GUARDRAIL: Request {request_id} was {req.status} by {resolved_by}")
        from app.ops import ring
        ring.record("approval", f"{req.action_type}: {req.title} {req.status}", ok=approved, by=resolved_by)

        if approved:
            # If this was a shell command approval, execute it with runtime injected vault secrets
            if req.action_type == "shell_execution":
                cmd = req.payload.get("command", "")
                refused = check_command(cmd) if cmd else None
                if refused:
                    # The second line of defence: some commands never run, even when approved.
                    logger.warning(f"GUARDRAIL: command refused by policy ({refused}): {cmd[:80]}")
                    req.payload["execution_result"] = {
                        "exit_code": None,
                        "blocked": True,
                        "output": f"Blocked by policy ({refused}). The command was NOT run, even though it was approved.",
                        "executed_at": time.time(),
                    }
                elif cmd:
                    try:
                        import subprocess
                        import os
                        from app.vault.service import export_env_map, redact_secrets
                        from app.edge.files import DESK_ROOT
                        env = os.environ.copy()
                        env.update(export_env_map())
                        res = subprocess.run(
                            cmd,
                            shell=True,
                            capture_output=True,
                            text=True,
                            timeout=30,
                            env=env,
                            cwd=str(DESK_ROOT),  # the workspace, where the agent's files are
                        )
                        raw_out = (res.stdout or "") + (res.stderr or "")
                        redacted_out = redact_secrets(raw_out)[:4000]
                        req.payload["execution_result"] = {
                            "exit_code": res.returncode,
                            "output": redacted_out,
                            "executed_at": time.time()
                        }
                    except Exception as exc:
                        req.payload["execution_result"] = {
                            "exit_code": -1,
                            "output": f"Execution error: {exc}",
                            "executed_at": time.time()
                        }

            elif req.action_type == "job_start":
                from app.jobs.manager import jobs_manager
                from app.vault.service import export_env_map
                cmd = req.payload.get("command", "")
                refused = check_command(cmd) if cmd else "empty command"
                if refused:
                    req.payload["execution_result"] = {"status": "blocked", "blocked": True, "ok": False, "exit_code": None,
                                                       "output": f"Blocked by policy ({refused}). Nothing was started.", "executed_at": time.time()}
                else:
                    job = jobs_manager.start(req.payload.get("name", "job"), req.payload.get("kind", "task"), cmd,
                                             req.payload.get("details", ""), req.payload.get("port"), export_env_map())
                    req.payload["execution_result"] = {"status": "started", "ok": True, "job_id": job["id"],
                                                       "output": f"Started job {job['id']} (pid {job['pid']}).", "executed_at": time.time()}

            elif req.action_type == "file_patch":
                # A proposed change to an EXISTING file. It is written only now, and only if the file still
                # holds exactly the text the operator was shown the diff against.
                from app.edge.files import resolve_path, write_file as fs_write, PathEscapeError
                path = req.payload.get("path", "")
                try:
                    target = resolve_path(path)
                except PathEscapeError as e:
                    req.payload["execution_result"] = {
                        "status": "rejected",
                        "ok": False,
                        "output": str(e),
                        "executed_at": time.time(),
                    }
                else:
                    try:
                        current = target.read_text(encoding="utf-8") if target.is_file() else None
                    except Exception:
                        current = None
                    if current != req.payload.get("old"):
                        req.payload["execution_result"] = {
                            "status": "stale",
                            "ok": False,
                            "output": f"{path} changed after this patch was proposed. Nothing was written; ask for a fresh proposal.",
                            "executed_at": time.time(),
                        }
                    else:
                        written = fs_write(path, req.payload.get("new", ""))
                        if written.get("ok"):
                            from app.chat.desk_tools import _remember
                            _remember(path, req.payload.get("new", ""))  # the agent may keep building a file the operator accepted
                        req.payload["execution_result"] = {
                            "status": "written" if written.get("ok") else "failed",
                            "ok": bool(written.get("ok")),
                            "output": f"Wrote {path}." if written.get("ok") else str(written.get("error", "write failed")),
                            "executed_at": time.time(),
                        }

            elif req.action_type == "intent_swap":
                # Signing is async and talks to the chain: the resolve endpoint runs it right after this
                # (near_chain/swap_exec.py). Until then nothing has moved.
                req.payload["execution_result"] = {
                    "status": "pending_execution",
                    "output": "Approved. The board wallet is about to sign the deposit.",
                    "executed_at": time.time()
                }

            try:
                from app.near_chain.audit import audit_trail
                audit_trail.record_action(
                    action_id=req.id,
                    action_type=req.action_type,
                    title=req.title,
                    operator=resolved_by,
                    payload=req.payload
                )
            except Exception as e:
                logger.error(f"Failed to record audit trail entry: {e}")

        return req

approval_manager = ApprovalManager()
