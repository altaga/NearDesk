"""
The board's browser.

With Playwright + Chromium installed (the Jetson), this is one persistent headless Chromium page the operator
and the agent both drive: navigate, click, type, press keys, scroll, read the page text, take screenshots.
Without Chromium (the Docker emulator) it says so, and `navigate` falls back to fetching the page over HTTP
so the agent can still read it. Interaction needs a real browser and fails with a clear message otherwise.
Nothing is faked: the status reports the engine actually in use.
"""

import asyncio
import ipaddress
import logging
import os
import re
import socket
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

log = logging.getLogger(__name__)

ARTIFACTS_DIR = Path(os.environ.get("DESK_ROOT", Path.cwd())) / ".desk" / "browser"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

NO_CHROMIUM = (
    "This board has no Chromium installed (Playwright is missing), so it cannot click or type. "
    "Install it with: pip install playwright && playwright install chromium"
)

_BLOCKED_HOSTS = frozenset({
    "localhost",
    "metadata.google.internal",
    "metadata.google",
    "metadata",
})


def public_http_url_or_error(url: str) -> Optional[str]:
    """Refuse loopback / link-local / private / metadata hosts (SSRF). None = ok."""
    try:
        parsed = urlparse(url)
    except Exception:
        return "Invalid URL."
    if parsed.scheme not in ("http", "https"):
        return "Only http(s) URLs can be opened."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in _BLOCKED_HOSTS:
        return "Internal addresses cannot be opened."
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, OSError):
        return None  # let the fetch fail normally
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except (ValueError, IndexError):
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return "Internal/private addresses cannot be opened."
    return None


def _playwright_available() -> bool:
    """True only when the Playwright package AND a downloaded Chromium are really there."""
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    roots = [Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])] if os.environ.get("PLAYWRIGHT_BROWSERS_PATH") else []
    roots += [Path.home() / ".cache" / "ms-playwright", Path("/ms-playwright")]
    for root in roots:
        for pattern in ("chromium-*/chrome-linux*/chrome", "chromium_headless_shell-*/chrome-linux*/headless_shell", "chromium-*/chrome-linux*/headless_shell"):
            if any(p.is_file() for p in root.glob(pattern)):
                return True
    return False


class BrowserRuntime:
    def __init__(self) -> None:
        self.active_url = ""
        self.last_screenshot_path: Optional[str] = None
        self.page_title = ""
        self.status = "idle"
        self._pw = None
        self._browser = None
        self._page = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ status
    def get_status(self) -> Dict[str, Any]:
        chromium = _playwright_available()
        return {
            "ok": True,
            "status": self.status,
            "url": self.active_url,
            "title": self.page_title,
            "has_screenshot": self.last_screenshot_path is not None and os.path.exists(self.last_screenshot_path),
            "engine": "Chromium (headless, interactive)" if chromium else "HTTP fetch only (no Chromium on this board)",
            "interactive": chromium,
            "sandboxed": True,
        }

    # ------------------------------------------------------------------ chromium session
    async def _ensure_page(self):
        if self._page is not None and not self._page.is_closed():
            return self._page
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=True, args=["--no-sandbox"])
        self._page = await self._browser.new_page(viewport={"width": 1280, "height": 720})
        return self._page

    async def close(self) -> None:
        for closer in (getattr(self._browser, "close", None), getattr(self._pw, "stop", None)):
            if closer:
                try:
                    await closer()
                except Exception:
                    pass
        self._pw = self._browser = self._page = None

    async def _snapshot(self, page) -> Dict[str, Any]:
        self.active_url = page.url
        self.page_title = await page.title()
        name = f"snap_{int(time.time() * 1000)}.png"
        path = ARTIFACTS_DIR / name
        await page.screenshot(path=str(path))
        self.last_screenshot_path = str(path)
        try:
            text = (await page.inner_text("body"))[:3000]
        except Exception:
            text = ""
        return {"url": self.active_url, "title": self.page_title, "text": text, "screenshot": name, "rendered": True}

    # ------------------------------------------------------------------ actions
    async def execute_action(self, action: str, url: Optional[str] = None, selector: Optional[str] = None, text: Optional[str] = None) -> Dict[str, Any]:
        async with self._lock:
            self.status = "busy"
            try:
                return await self._execute(action, url, selector, text)
            except Exception as e:
                return {"ok": False, "error": str(e)[:300]}
            finally:
                self.status = "idle"

    async def _execute(self, action: str, url: Optional[str], selector: Optional[str], text: Optional[str]) -> Dict[str, Any]:
        chromium = _playwright_available()

        if action in ("open", "navigate"):
            if not url:
                return {"ok": False, "error": "navigate needs a url"}
            blocked = public_http_url_or_error(url)
            if blocked:
                return {"ok": False, "error": blocked}
            if chromium:
                page = await self._ensure_page()
                await page.goto(url, timeout=15000, wait_until="domcontentloaded")
                return {"ok": True, "action": action, **await self._snapshot(page)}
            return await self._fetch_over_http(url, action)

        if action in ("click", "type", "press", "scroll", "back", "read", "screenshot"):
            if not chromium:
                return {"ok": False, "error": NO_CHROMIUM} if action != "screenshot" else {"ok": True, "action": "screenshot", "url": self.active_url, "has_screenshot": False}
            page = await self._ensure_page()
            if action == "click":
                if not selector:
                    return {"ok": False, "error": "click needs a selector (CSS) or text=..."}
                await page.click(selector, timeout=8000)
            elif action == "type":
                if not selector or text is None:
                    return {"ok": False, "error": "type needs a selector and text"}
                await page.fill(selector, text, timeout=8000)
            elif action == "press":
                await page.keyboard.press(text or "Enter")
            elif action == "scroll":
                await page.mouse.wheel(0, int(text or 600))
            elif action == "back":
                await page.go_back(timeout=8000)
            await page.wait_for_timeout(400)
            return {"ok": True, "action": action, **await self._snapshot(page)}

        return {"ok": False, "error": f"Unknown browser action: {action}"}

    async def _fetch_over_http(self, url: str, action: str) -> Dict[str, Any]:
        import httpx

        blocked = public_http_url_or_error(url)
        if blocked:
            return {"ok": False, "error": blocked}
        try:
            # No automatic redirects: an open redirect must not land on an internal host.
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
                res = await client.get(url, headers={"user-agent": "NearDesk-board/1"})
        except Exception as fe:
            return {"ok": False, "error": f"Could not open {url}: {fe}"}
        if res.is_redirect:
            return {"ok": False, "error": "Redirects are not followed from the HTTP fallback."}
        html = res.text[:200_000]
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        body = re.sub(r"<(script|style)[^>]*>.*?</(?:script|style)>", " ", html, flags=re.I | re.S)
        self.active_url = str(res.url)
        self.page_title = m.group(1).strip() if m else self.active_url
        self.last_screenshot_path = None
        return {
            "ok": True,
            "action": action,
            "url": self.active_url,
            "title": self.page_title,
            "text": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()[:3000],
            "rendered": False,
        }

    def get_preview_image(self) -> Optional[bytes]:
        if self.last_screenshot_path and os.path.exists(self.last_screenshot_path):
            try:
                return Path(self.last_screenshot_path).read_bytes()
            except Exception:
                return None
        return None


browser_runtime = BrowserRuntime()
