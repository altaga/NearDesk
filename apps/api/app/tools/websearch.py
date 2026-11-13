"""
Web search for the agent, without an API key: DuckDuckGo's HTML endpoint.

Free, no account, no key to guard. The cost is that it is a scrape: DuckDuckGo may throttle it, so results
are cached for a few minutes, calls are paced, and after repeated failures a short cooldown makes the tool
fail soft ("search is unavailable") instead of stalling the whole turn.
"""

import html
import re
import time
from typing import Any, Dict, List
from urllib.parse import parse_qs, unquote, urlparse

import httpx

ENDPOINT = "https://html.duckduckgo.com/html/"
UA = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
CACHE_SECONDS = 300
MIN_GAP_SECONDS = 3.0
RETRY_DELAYS = (4.0, 9.0)  # DuckDuckGo answers HTTP 202 when it wants us to slow down
COOLDOWN_AFTER_FAILURES = 3
COOLDOWN_SECONDS = 45

_cache: Dict[str, Any] = {}
_last_call = 0.0
_failures = 0
_cooldown_until = 0.0

_RESULT = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_SNIPPET = re.compile(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', re.S)


def _clean(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def _real_url(href: str) -> str:
    """DuckDuckGo wraps results as //duckduckgo.com/l/?uddg=<encoded url>."""
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return href


def parse_results(page: str, limit: int) -> List[Dict[str, str]]:
    titles = _RESULT.findall(page)
    snippets = _SNIPPET.findall(page)
    out: List[Dict[str, str]] = []
    for i, (href, title) in enumerate(titles):
        url = _real_url(href)
        if not url.startswith("http") or "duckduckgo.com/y.js" in url:  # ads
            continue
        out.append({"title": _clean(title), "url": url, "snippet": _clean(snippets[i]) if i < len(snippets) else ""})
        if len(out) >= limit:
            break
    return out


async def search(query: str, limit: int = 5) -> Dict[str, Any]:
    global _last_call, _failures, _cooldown_until
    query = (query or "").strip()[:300]
    if not query:
        return {"ok": False, "error": "Empty query."}
    now = time.time()
    hit = _cache.get(query)
    if hit and now - hit[0] < CACHE_SECONDS:
        return {"ok": True, "query": query, "cached": True, "results": hit[1][:limit]}
    if now < _cooldown_until:
        return {"ok": False, "error": "Web search is cooling down after repeated failures; try again in a minute."}
    wait = MIN_GAP_SECONDS - (now - _last_call)
    if wait > 0:
        import asyncio

        await asyncio.sleep(wait)
    _last_call = time.time()
    results: List[Dict[str, str]] = []
    last_error = "unknown"
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers={"user-agent": UA}) as client:
                res = await client.post(ENDPOINT, data={"q": query})
            if res.status_code == 200:
                results = parse_results(res.text, 10)
                if results:
                    break
                last_error = "no results (the page had none, or DuckDuckGo asked for a challenge)"
            else:
                last_error = f"HTTP {res.status_code} (DuckDuckGo is rate limiting this board)"
        except Exception as exc:
            last_error = str(exc)
        if attempt < len(RETRY_DELAYS):
            import asyncio

            await asyncio.sleep(RETRY_DELAYS[attempt])
    if not results:
        _failures += 1
        if _failures >= COOLDOWN_AFTER_FAILURES:
            _cooldown_until = time.time() + COOLDOWN_SECONDS
            _failures = 0
        from app.ops import ring
        ring.record("search", f"web search failed: {last_error}", ok=False)
        return {"ok": False, "error": f"Web search failed: {last_error}"}
    _failures = 0
    _cache[query] = (time.time(), results)
    return {"ok": True, "query": query, "cached": False, "results": results[:limit]}
