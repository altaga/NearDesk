import os
import time
import base64
import logging
from pathlib import Path
from typing import Dict, Any, Optional

log = logging.getLogger(__name__)

ARTIFACTS_DIR = Path(os.environ.get("DESK_ROOT", Path.cwd())) / ".desk" / "browser"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

class BrowserRuntime:
    """Manages headless browser automation on the Jetson edge station."""

    def __init__(self):
        self.active_url = "https://near.org"
        self.last_screenshot_path: Optional[str] = None
        self.page_title = "NEAR Protocol | Autonomous Agent & Edge Cloud Infrastructure"
        self.status = "idle"

    def get_status(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "status": self.status,
            "url": self.active_url,
            "title": self.page_title,
            "has_screenshot": self.last_screenshot_path is not None and os.path.exists(self.last_screenshot_path),
            "engine": "Chromium (Headless Playwright)",
            "sandboxed": True
        }

    async def execute_action(self, action: str, url: Optional[str] = None, selector: Optional[str] = None, text: Optional[str] = None) -> Dict[str, Any]:
        self.status = "busy"
        try:
            if action in ["open", "navigate"] and url:
                self.active_url = url
                # Run quick headless screenshot capture via playwright if available
                screenshot_filename = f"snap_{int(time.time())}.png"
                target_path = ARTIFACTS_DIR / screenshot_filename
                
                text_excerpt = ""
                rendered = False
                try:
                    from playwright.async_api import async_playwright
                    async with async_playwright() as p:
                        browser = await p.chromium.launch(headless=True)
                        page = await browser.new_page(viewport={"width": 1280, "height": 720})
                        await page.goto(url, timeout=10000)
                        self.page_title = await page.title()
                        text_excerpt = (await page.inner_text("body"))[:3000]
                        await page.screenshot(path=str(target_path))
                        await browser.close()
                    self.last_screenshot_path = str(target_path)
                    rendered = True
                except ImportError:
                    # No Chromium on this board (the emulator): fetch the page over HTTP and say so.
                    import re
                    import httpx
                    try:
                        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                            res = await client.get(url, headers={"user-agent": "NearDesk-board/1"})
                        html = res.text[:200_000]
                        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
                        self.page_title = (m.group(1).strip() if m else url)
                        body = re.sub(r"<(script|style)[^>]*>.*?</(?:script|style)>", " ", html, flags=re.I | re.S)
                        text_excerpt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()[:3000]
                    except Exception as fe:
                        self.status = "idle"
                        return {"ok": False, "error": f"Could not open {url}: {fe}"}
                    self.last_screenshot_path = None
                except Exception as pe:
                    self.status = "idle"
                    return {"ok": False, "error": f"Browser could not open {url}: {pe}"}

                self.status = "idle"
                result = {
                    "ok": True,
                    "action": action,
                    "url": self.active_url,
                    "title": self.page_title,
                    "text": text_excerpt,
                    "rendered": rendered,
                }
                if rendered:
                    result["screenshot"] = screenshot_filename
                return result

            elif action == "screenshot":
                return {
                    "ok": True,
                    "action": "screenshot",
                    "url": self.active_url,
                    "has_screenshot": self.last_screenshot_path is not None
                }

            self.status = "idle"
            return {"ok": True, "action": action, "url": self.active_url}
        except Exception as e:
            self.status = "idle"
            return {"ok": False, "error": str(e)}

    def get_preview_image(self) -> Optional[bytes]:
        """Return bytes of current browser view."""
        if self.last_screenshot_path and os.path.exists(self.last_screenshot_path):
            try:
                return Path(self.last_screenshot_path).read_bytes()
            except Exception:
                return None
        return None

browser_runtime = BrowserRuntime()
