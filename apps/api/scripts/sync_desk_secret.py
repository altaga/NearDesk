"""
Sync DESK_AUTH_SECRET from the repo secrets.env into the web .env.local.

The web app and the desk API must sign sessions with the same secret (that is
how the web accepts the tokens the API issues). In production both read it
from the environment; locally the web needs it in apps/web/.env.local.

The value is never printed.

Run: .venv\\Scripts\\python.exe scripts\\sync_desk_secret.py
"""

import hashlib
import re
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
REPO = API_DIR.parent.parent

SECRETS = REPO / "secrets.env"
WEB_ENV = REPO / "apps" / "web" / ".env.local"


def read_secret(path: Path) -> str:
    if not path.exists():
        return ""
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == "DESK_AUTH_SECRET":
            return value.strip().strip('"').strip("'")
    return ""


def main() -> int:
    secret = read_secret(SECRETS)
    if not secret:
        print(f"DESK_AUTH_SECRET not found in {SECRETS}")
        return 1

    fingerprint = hashlib.sha256(secret.encode("utf-8")).hexdigest()[:12]

    lines = []
    if WEB_ENV.exists():
        lines = WEB_ENV.read_text(encoding="utf-8").splitlines()

    replaced = False
    for index, line in enumerate(lines):
        if re.match(r"^\s*DESK_AUTH_SECRET\s*=", line):
            lines[index] = f"DESK_AUTH_SECRET={secret}"
            replaced = True
    if not replaced:
        lines.append(f"DESK_AUTH_SECRET={secret}")

    WEB_ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"DESK_AUTH_SECRET synced into {WEB_ENV} (sha256[:12]={fingerprint})")
    print("restart the web dev server so it picks the new value")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
