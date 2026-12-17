"""Fetch NPCI's public statistics JSON from inside a real browser page.

npci.org.in loads every statistics table from JSON endpoints under /api/.
The site's CDN refuses plain HTTP clients, so we open the public page in
headless Chromium and call the same endpoints the page itself calls.
We do not hide automation, rotate IPs or impersonate other clients.
"""

import asyncio
import json
import time
from urllib.parse import urlencode

from playwright.async_api import async_playwright

from .datasets import BASE

_FETCH_JS = """
async (u) => {
  const r = await fetch(u, {headers: {'Accept': 'application/json'}});
  const t = await r.text();
  return [r.status, t];
}
"""


class FetchError(RuntimeError):
    pass


class Blocked(FetchError):
    """NPCI's CDN rejects this machine outright; retrying from here is pointless."""


REJECTED = "Request Rejected"  # title of the CDN's block page
MAX_REJECTED = 12  # rejections in a row, across fresh sessions, before we give up


class NPCIClient:
    def __init__(self, start_page: str, delay: float = 2.0, concurrency: int = 1):
        self.start_page = start_page
        self.delay = delay
        self.sem = asyncio.Semaphore(concurrency)
        self.calls = 0
        # NPCI's CDN can serve an older copy of an API response for a given URL
        # (seen: a December revision hidden behind a cached copy from the 1st).
        # Request headers do not bypass it; a per-run query token does.
        self.run_token = str(int(time.time()))
        self.ok = 0  # successful API calls
        self.rejected_streak = 0
        self.blocked = False
        self._renewing = None

    async def __aenter__(self):
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=True)
        self._context = None
        await self._open_session()
        return self

    async def _open_session(self):
        """Open the public page in a new browser context (new cookies)."""
        if self._context is not None:
            await self._context.close()
        self._context = await self._browser.new_context()
        self._page = await self._context.new_page()
        resp = await self._page.goto(self.start_page, wait_until="domcontentloaded", timeout=90_000)
        if resp is None or resp.status != 200:
            raise FetchError(f"Could not open {self.start_page}: HTTP {resp.status if resp else 'none'}")
        # Let the page's own scripts run, as they would for a visitor.
        await self._page.wait_for_timeout(5_000)

    async def _renew_session(self):
        """Start one fresh session even when several requests ask at once."""
        if self._renewing is None:
            async def run():
                try:
                    print("  CDN rejected the session; opening a fresh one", flush=True)
                    await self._open_session()
                finally:
                    self._renewing = None
            self._renewing = asyncio.ensure_future(run())
        await asyncio.shield(self._renewing)

    async def __aexit__(self, *exc):
        await self._browser.close()
        await self._pw.stop()

    async def get(self, path: str, params: dict, retries: int = 4):
        """Return parsed JSON for /api/<path>?<params>, or None when NPCI has no data."""
        url = f"/api/{path}?{urlencode({**params, '_': self.run_token})}"
        last = None
        for attempt in range(retries):
            if self.blocked:
                raise Blocked(f"{BASE}{url}: skipped, NPCI is rejecting this machine")
            async with self.sem:
                status, text = await self._page.evaluate(_FETCH_JS, url)
                self.calls += 1
                await asyncio.sleep(self.delay)
            body = None
            if status == 200:
                try:
                    body = json.loads(text)
                except json.JSONDecodeError:
                    # Seen on GitHub runners: HTTP 200 with an empty or HTML body. Retry.
                    last = f"HTTP 200 with non-JSON body ({text[:60]!r})"
            if REJECTED in (text or "")[:300]:
                # The CDN's block page. A new session sometimes clears it; if it
                # keeps coming back, NPCI is blocking this IP: stop early.
                last = "CDN block page (Request Rejected)"
                self.rejected_streak += 1
                if self.rejected_streak >= MAX_REJECTED:
                    self.blocked = True
                    raise Blocked(f"{BASE}{url}: {last}")
                await self._renew_session()
                continue
            if isinstance(body, dict):
                self.rejected_streak = 0
                self.ok += 1
                # NPCI returns HTTP 200 with {"status": 404} when a period has no data.
                if body.get("status") == 404:
                    return None
                if body.get("status") not in (200, None):
                    raise FetchError(f"{url}: body status {body.get('status')}")
                return body
            if status != 200:
                last = f"HTTP {status}"
            # 403 here means the CDN is rate-limiting us: wait it out, then slow down.
            wait = (30, 90, 180, 300)[attempt] if status == 403 else 5 * (attempt + 1)
            if status == 403:
                self.delay = min(self.delay * 1.5, 5.0)
            print(f"  {last} on {path}; waiting {wait}s", flush=True)
            await asyncio.sleep(wait)
        raise FetchError(f"{BASE}{url}: {last}")
