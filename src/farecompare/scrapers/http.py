"""Polite HTTP client for static-page scrapers.

Honors all requirements from Phase 2's "Polite scraping" rules:
- Per-host minimum 2-second delay between requests (configurable)
- Random User-Agent rotation from a small pool of real browser strings
- robots.txt enforcement via urllib.robotparser, cached per host
- HTTP 429/503 → 60-second backoff, retry up to 3 times, then give up
- `From: <contact-email>` header on every request

Designed to be reused by every static-page scraper. Playwright-based scrapers
use playwright_client.py instead but follow the same throttling rules."""

from __future__ import annotations

import asyncio
import random
import time
from typing import Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from farecompare.log import get_logger

logger = get_logger(__name__)

CONTACT_EMAIL = "harshmeet@100x.inc"
DEFAULT_MIN_INTERVAL_SECONDS = 2.0
RETRY_BACKOFF_SECONDS = 60.0
MAX_RETRIES = 3

# Five realistic, recent browser User-Agents. Rotated to look organic.
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
]


class RobotsBlocked(Exception):
    """robots.txt forbids access to the requested URL."""


class FetchError(Exception):
    """Persistent fetch failure after retries — caller should log and skip."""


def _host(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class PoliteClient:
    """Per-host throttled httpx wrapper.

    One PoliteClient instance is shared across requests within a scraper run.
    The `_last_request_at` map enforces the minimum interval per host so we
    don't accidentally hammer a single domain when scraping many URLs."""

    def __init__(self, min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS):
        self.min_interval_seconds = min_interval_seconds
        self._last_request_at: dict[str, float] = {}
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._robots_cache: dict[str, RobotFileParser | None] = {}
        self._robots_lock = asyncio.Lock()

    def _lock_for(self, host: str) -> asyncio.Lock:
        if host not in self._host_locks:
            self._host_locks[host] = asyncio.Lock()
        return self._host_locks[host]

    async def _throttle(self, host: str) -> None:
        async with self._lock_for(host):
            now = time.monotonic()
            last = self._last_request_at.get(host, 0.0)
            delta = now - last
            if delta < self.min_interval_seconds:
                await asyncio.sleep(self.min_interval_seconds - delta)
            self._last_request_at[host] = time.monotonic()

    async def _load_robots(self, host: str) -> RobotFileParser | None:
        async with self._robots_lock:
            if host in self._robots_cache:
                return self._robots_cache[host]

        robots_url = f"{host}/robots.txt"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(robots_url, headers={"User-Agent": random.choice(USER_AGENTS)})
            if resp.status_code >= 400:
                # No robots.txt or unreachable → treat as permissive
                rp = None
            else:
                rp = RobotFileParser()
                rp.parse(resp.text.splitlines())
        except (httpx.RequestError, httpx.HTTPError) as exc:
            logger.warning("robots.txt fetch failed for %s: %s — assuming permissive", host, exc)
            rp = None

        async with self._robots_lock:
            self._robots_cache[host] = rp
        return rp

    async def can_fetch(self, url: str) -> bool:
        rp = await self._load_robots(_host(url))
        if rp is None:
            return True
        # Robotparser checks against the path; pass the full URL.
        return rp.can_fetch("*", url)

    async def get(
        self,
        url: str,
        *,
        extra_headers: Optional[dict] = None,
        respect_robots: bool = True,
    ) -> httpx.Response:
        host = _host(url)
        if respect_robots and not await self.can_fetch(url):
            raise RobotsBlocked(f"robots.txt forbids {url}")

        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "From": CONTACT_EMAIL,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if extra_headers:
            headers.update(extra_headers)

        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            await self._throttle(host)
            try:
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                    resp = await client.get(url, headers=headers)
            except (httpx.RequestError, httpx.HTTPError) as exc:
                last_exc = exc
                logger.warning("attempt %d for %s failed: %s", attempt, url, exc)
                await asyncio.sleep(RETRY_BACKOFF_SECONDS / 6)  # 10s backoff on connect/read errors
                continue

            if resp.status_code in (429, 503):
                logger.warning(
                    "%s returned %d (rate-limited / unavailable) — backing off %ds (attempt %d/%d)",
                    url,
                    resp.status_code,
                    RETRY_BACKOFF_SECONDS,
                    attempt,
                    MAX_RETRIES,
                )
                await asyncio.sleep(RETRY_BACKOFF_SECONDS)
                continue

            if resp.status_code >= 400:
                # Other 4xx/5xx — don't retry, raise so caller can log + skip
                raise FetchError(f"{url} returned HTTP {resp.status_code}")

            return resp

        raise FetchError(
            f"{url} failed after {MAX_RETRIES} attempts (last exception: {last_exc!r})"
        )
