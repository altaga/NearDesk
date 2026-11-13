"""The board's cloud identity: the device token the cloud hands out once, at pairing."""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.config import settings

PATH: Path = settings.DATA_DIR / "cloud_link.json"


@dataclass(frozen=True)
class Credentials:
    device_id: str
    device_token: str
    owner_account: str
    cloud_url: str


def load() -> Optional[Credentials]:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    device_id = str(data.get("device_id") or "")
    token = str(data.get("device_token") or "")
    if not device_id or not token:
        return None
    return Credentials(device_id, token, str(data.get("owner_account") or ""), str(data.get("cloud_url") or settings.DESK_CLOUD_URL))


def save(device_id: str, device_token: str, owner_account: str) -> Credentials:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {"device_id": device_id, "device_token": device_token, "owner_account": owner_account, "cloud_url": settings.DESK_CLOUD_URL}
    PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(PATH, 0o600)  # owner-only; a no-op where the OS ignores it
    except OSError:
        pass
    return Credentials(device_id, device_token, owner_account, settings.DESK_CLOUD_URL)


def clear() -> None:
    try:
        PATH.unlink()
    except FileNotFoundError:
        pass
