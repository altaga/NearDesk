"""
The board's link to the NearDesk cloud.

Setup is the only thing that is local. The operator pairs the board once (a
short code, claimed from their signed-in desk); after that the board never
accepts an inbound connection: it dials OUT to the cloud relay with its device
token and answers the requests the relay pushes down, by calling its own API.
The desk (anywhere) talks to the board through the cloud, never to its address.
"""

import asyncio
import base64
import json
import logging
import socket
import time
from typing import Any, Dict, Optional

import httpx
import websockets
from fastapi import HTTPException, Request

from app.board import identity
from app.board.pairing import pairing_manager
from app.config import settings
from app.cloudlink import store

logger = logging.getLogger("neardesk.cloudlink")

LOCAL_API = "http://127.0.0.1:8000"
VIA_HEADER = "x-neardesk-via"
POLL_SECONDS = 2.0
CHUNK_BYTES = 64 * 1024
_DROP_RESPONSE_HEADERS = {"connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding"}
VERSION = "0.1.0"


def require_local(request: Request) -> None:
    """Setup endpoints only answer a request made on the board's own network, never one relayed from the cloud."""
    if request.headers.get(VIA_HEADER):
        raise HTTPException(status_code=403, detail="This is a local setup action. Do it from the board's own network.")


def came_through_relay(request: Request) -> bool:
    """
    True only for a request this board's own relay link made. The header alone proves nothing (anyone
    on the network can type it); the link calls the API over loopback, which they cannot.
    """
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1") and request.headers.get(VIA_HEADER) == "relay"


def _hostname() -> str:
    try:
        return socket.gethostname() or "board"
    except OSError:
        return "board"


def _ws_url(cloud_url: str) -> str:
    base = cloud_url.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    return f"{base}/v1/agent/connect"


class CloudLink:
    def __init__(self) -> None:
        self.state = "offline" if store.load() else "unpaired"
        self.code: Optional[str] = None
        self.code_expires_at: float = 0.0
        self.error: Optional[str] = None
        self._poll_task: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self._ws: Optional[Any] = None
        self._requests: Dict[str, asyncio.Task] = {}
        self._send_lock = asyncio.Lock()
        self._http: Optional[httpx.AsyncClient] = None
        self._established = False

    # ------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        creds = store.load()
        pairing = self.state == "pairing"
        return {
            "state": self.state,
            "linked": creds is not None,
            "device_id": creds.device_id if creds else None,
            "owner_account": creds.owner_account if creds else None,
            "cloud_url": settings.DESK_CLOUD_URL,
            "board_id": identity.board_id(),
            "code": self.code if pairing else None,
            "code_expires_in": max(0, int(self.code_expires_at - time.time())) if pairing else 0,
            "error": self.error,
        }

    # ----------------------------------------------------------- pairing
    async def start_pairing(self) -> Dict[str, Any]:
        """Ask the cloud for a code to show the operator. Local setup only."""
        if not settings.DESK_CLOUD_URL:
            raise HTTPException(status_code=503, detail="DESK_CLOUD_URL is not configured on this board.")
        if store.load():
            raise HTTPException(status_code=409, detail="This board is already paired. Unlink it first to pair it again.")
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.post(
                    f"{settings.DESK_CLOUD_URL.rstrip('/')}/v1/pair/start",
                    json={"name": identity.HARDWARE_TYPE, "hostname": _hostname(), "board_id": identity.board_id()},
                )
            res.raise_for_status()
            data = res.json()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"The NearDesk cloud did not answer: {exc}")
        self.code = str(data["code"])
        self.code_expires_at = time.time() + int(data.get("expires_in", 600))
        self.error = None
        self.state = "pairing"
        self._poll_task = asyncio.create_task(self._poll(str(data["poll_token"])))
        return self.status()

    async def _poll(self, poll_token: str) -> None:
        base = settings.DESK_CLOUD_URL.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                while time.time() < self.code_expires_at:
                    res = await client.post(f"{base}/v1/pair/poll", json={"poll_token": poll_token})
                    if res.status_code in (404, 410):
                        raise RuntimeError("The pairing code expired or was rejected.")
                    res.raise_for_status()
                    data = res.json()
                    if data.get("status") == "paired":
                        creds = store.save(str(data["device_id"]), str(data["device_token"]), str(data.get("owner_account") or ""))
                        # The claimer is the board's owner from now on.
                        if creds.owner_account:
                            pairing_manager.claim_board(
                                board_id=identity.board_id(),
                                ip_address="cloud",
                                near_account=creds.owner_account,
                                register_hardware=False,
                            )
                        self.code = None
                        self.state = "offline"
                        self._wake.set()
                        logger.info("paired to the cloud as %s (owner %s)", creds.device_id, creds.owner_account)
                        return
                    await asyncio.sleep(POLL_SECONDS)
            raise RuntimeError("The pairing code expired before it was claimed.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("pairing failed: %s", exc)
            self.error = str(exc)
            self.code = None
            self.state = "unpaired"

    async def unlink(self) -> None:
        """Forget this board's cloud identity."""
        store.clear()
        pairing_manager.release_ownership()
        self.state = "unpaired"
        self.code = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass

    # ------------------------------------------------------------ relay
    async def run(self) -> None:
        """Keep the relay socket open for as long as the board is paired. Redials forever."""
        self._http = httpx.AsyncClient(base_url=LOCAL_API, timeout=None)
        delay = 1.0
        while True:
            creds = store.load()
            if not creds:
                self._wake.clear()
                await self._wake.wait()
                continue
            self._established = False
            try:
                await self._session(creds)
            except asyncio.CancelledError:
                await self._http.aclose()
                raise
            except websockets.exceptions.InvalidStatus as exc:
                if exc.response.status_code == 401:
                    # The cloud no longer knows this device (unpaired from the cloud side):
                    # forget the identity so the board can be set up again.
                    logger.warning("the cloud rejected this board's token: unlinking")
                    store.clear()
                    pairing_manager.release_ownership()
                else:
                    logger.warning("relay connection refused: HTTP %s", exc.response.status_code)
            except Exception as exc:  # noqa: BLE001 - the board must keep dialing
                logger.warning("relay connection lost: %s", exc)
            self.state = "offline" if store.load() else "unpaired"
            if self._established:
                delay = 1.0  # it was up: redial at once; backoff is only for repeated failures to connect
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    async def _session(self, creds: store.Credentials) -> bool:
        async with websockets.connect(
            _ws_url(creds.cloud_url or settings.DESK_CLOUD_URL),
            additional_headers={"Authorization": f"Bearer {creds.device_token}"},
            ping_interval=20,
            ping_timeout=60,
            open_timeout=30,
            max_size=None,
        ) as ws:
            self._ws = ws
            self._established = True
            self.state = "online"
            self.error = None
            logger.info("connected to the cloud relay as %s", creds.device_id)
            await self._send({"t": "hello", "version": VERSION, "hostname": _hostname(), "board_id": identity.board_id()})
            beat = asyncio.create_task(self._heartbeat())
            try:
                async for raw in ws:
                    self._dispatch(raw)
            finally:
                beat.cancel()
                self._ws = None
                for task in self._requests.values():
                    task.cancel()
                self._requests.clear()
        return True

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(25)
            try:
                await self._send({"t": "beat"})
            except Exception:  # noqa: BLE001 - the reader notices the drop
                return

    def _dispatch(self, raw: Any) -> None:
        try:
            frame = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
        except ValueError:
            return
        kind = frame.get("t")
        if kind == "req":
            self._requests[frame["id"]] = asyncio.create_task(self._serve(frame))
        elif kind == "cancel":
            task = self._requests.pop(frame.get("id", ""), None)
            if task:
                task.cancel()

    async def _send(self, frame: Dict[str, Any]) -> None:
        ws = self._ws
        if ws is None:
            return
        async with self._send_lock:
            await ws.send(json.dumps(frame))

    async def _serve(self, frame: Dict[str, Any]) -> None:
        """Answer one relayed request by calling this board's own API."""
        rid = frame["id"]
        try:
            body = base64.b64decode(frame["body"]) if frame.get("body") else None
            headers = {k: v for k, v in (frame.get("headers") or {}).items() if k.lower() != VIA_HEADER}
            headers[VIA_HEADER] = "relay"  # setup endpoints refuse anything that came through the cloud
            async with self._http.stream(frame["method"], frame["path"], content=body, headers=headers) as response:
                out = {k: v for k, v in response.headers.items() if k.lower() not in _DROP_RESPONSE_HEADERS}
                await self._send({"t": "res", "id": rid, "status": response.status_code, "headers": out})
                async for piece in response.aiter_bytes(CHUNK_BYTES):
                    if piece:
                        await self._send({"t": "chunk", "id": rid, "b64": base64.b64encode(piece).decode("ascii")})
            await self._send({"t": "end", "id": rid})
        except asyncio.CancelledError:
            raise
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("relayed request %s failed: %s", rid, exc)
            await self._send({"t": "end", "id": rid, "error": "board_unreachable"})
        except Exception as exc:  # noqa: BLE001 - one bad request must not drop the socket
            logger.warning("relayed request %s crashed: %s", rid, exc)
            try:
                await self._send({"t": "end", "id": rid, "error": "board_error"})
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._requests.pop(rid, None)


cloud_link = CloudLink()
