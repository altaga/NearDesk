"""
Background jobs on the board: real supervised processes.

A job is a command the board really runs, detached from any request, with its output in a log file. It
keeps running when the browser goes away, and its status, exit code and CPU use are read from the operating
system, never made up. Kinds are labels the UI groups by:

  service  a long-running process (a dev server, a bot); stays "running" until stopped or it dies
  task     runs to completion (a build, a script)
  check    a verification run (lint, types, tests, vulnerabilities)
  research a research brief writer
  deploy   a deploy / rollback recipe run

Starting arbitrary commands is gated by the operator (see main.py / chat tools); this module only runs
what it is handed. Metadata survives a restart of the API: a job whose process is gone is shown as
"lost" with what is known, rather than pretending it still runs.
"""

import json
import os
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from app.config import settings

JOBS_FILE = settings.DATA_DIR / "jobs.json"
LOG_DIR = settings.DATA_DIR / "job-logs"
MAX_JOBS_KEPT = 100
MAX_LOG_TAIL = 20_000


class JobsManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: Dict[str, subprocess.Popen] = {}
        self.jobs: Dict[str, Dict[str, Any]] = {}
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._load()

    # ------------------------------------------------------------ persistence
    def _load(self) -> None:
        try:
            self.jobs = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.jobs = {}
        for job in self.jobs.values():
            if job.get("status") == "running" and not self._alive(job.get("pid")):
                job["status"] = "lost"
                job["ended_at"] = job.get("ended_at") or time.time()
                job["note"] = "The board restarted while this was running; its process is gone."

    def _save(self) -> None:
        keep = sorted(self.jobs.values(), key=lambda j: j.get("created_at", 0), reverse=True)[:MAX_JOBS_KEPT]
        self.jobs = {j["id"]: j for j in keep}
        try:
            JOBS_FILE.write_text(json.dumps(self.jobs), encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _alive(pid: Optional[int]) -> bool:
        if not pid:
            return False
        try:
            p = psutil.Process(pid)
            return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            return False

    # ------------------------------------------------------------ state
    def _refresh(self, job: Dict[str, Any]) -> None:
        if job.get("status") != "running":
            return
        proc = self._procs.get(job["id"])
        if proc is not None:
            code = proc.poll()
            if code is None:
                try:
                    job["cpu_usage"] = round(psutil.Process(proc.pid).cpu_percent(interval=None), 1)
                except psutil.Error:
                    pass
                return
            job["status"] = "completed" if code == 0 else "failed"
            job["exit_code"] = code
            job["ended_at"] = time.time()
            job["cpu_usage"] = 0.0
            self._procs.pop(job["id"], None)
            self._save()
        elif not self._alive(job.get("pid")):
            job["status"] = "lost"
            job["ended_at"] = job.get("ended_at") or time.time()
            self._save()

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            for job in self.jobs.values():
                self._refresh(job)
            rows = sorted(self.jobs.values(), key=lambda j: j.get("created_at", 0), reverse=True)
            return [{k: v for k, v in j.items() if k != "env_names"} for j in rows]

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self.jobs.get(job_id)
            if job:
                self._refresh(job)
            return dict(job) if job else None

    # ------------------------------------------------------------ run
    def start(self, name: str, kind: str, command: str, details: str = "", port: Optional[int] = None, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Run `command` in the workspace, detached, logging to a file. The caller has already got approval."""
        from app.edge.files import DESK_ROOT

        job_id = f"job-{uuid.uuid4().hex[:8]}"
        log_path = LOG_DIR / f"{job_id}.log"
        merged = os.environ.copy()
        merged.update(env or {})
        log = open(log_path, "ab", buffering=0)
        try:
            proc = subprocess.Popen(
                ["sh", "-c", command],
                cwd=str(DESK_ROOT),
                env=merged,
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,  # its own process group, so stopping it stops its children too
            )
        finally:
            log.close()
        job = {
            "id": job_id, "name": name[:80], "kind": kind, "command": command, "status": "running", "pid": proc.pid,
            "cpu_usage": 0.0, "created_at": time.time(), "started_at": time.time(),
            "details": details or command[:200], "log": str(log_path), "port": port,
        }
        with self._lock:
            self.jobs[job_id] = job
            self._procs[job_id] = proc
            self._save()
        from app.ops import ring
        ring.record("job", f"started {kind} '{name}' (pid {proc.pid})")
        return dict(job)

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return False
            self._refresh(job)
            if job.get("status") != "running":
                return True
            pid = job.get("pid")
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            proc = self._procs.get(job_id)
            deadline = time.time() + 3
            while time.time() < deadline and (proc.poll() is None if proc else self._alive(pid)):
                time.sleep(0.1)
            if (proc.poll() is None) if proc else self._alive(pid):
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            job["status"] = "stopped"
            job["ended_at"] = time.time()
            job["cpu_usage"] = 0.0
            self._procs.pop(job_id, None)
            self._save()
            return True

    def logs(self, job_id: str, tail: int = 8000) -> Optional[str]:
        job = self.get(job_id)
        if not job:
            return None
        try:
            data = Path(job["log"]).read_bytes()
        except OSError:
            return ""
        from app.vault.service import redact_secrets

        return redact_secrets(data[-min(tail, MAX_LOG_TAIL):].decode("utf-8", errors="replace"))


jobs_manager = JobsManager()
