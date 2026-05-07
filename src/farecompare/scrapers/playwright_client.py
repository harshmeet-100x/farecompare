"""Shared Playwright helper for scrapers that need a real browser.

Used by RideGuru, Uber Newsroom, and Lyft Newsroom — sites that 403/406 on
plain httpx requests because of Cloudflare or similar TLS-fingerprint
bot-detection. Per-host throttling is enforced by sharing a PoliteClient
instance from the scraper, so we don't double-implement rate limiting."""

from __future__ import annotations

import asyncio
import contextlib
from typing import AsyncIterator, Optional

from farecompare.log import get_logger

logger = get_logger(__name__)


@contextlib.asynccontextmanager
async def chromium_page(
    *,
    user_agent: Optional[str] = None,
    viewport: tuple[int, int] = (1280, 800),
) -> AsyncIterator:
    """Context manager yielding a Playwright Page. Closes everything on exit."""
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "playwright is required; run `uv sync && uv run playwright install chromium`"
        ) from exc

    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(
                headless=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
        except Exception as exc:
            # Common cause: Playwright doesn't ship Chromium binaries for very new
            # Ubuntu releases (e.g. 26.04 at the time of writing). The scrapers
            # that depend on this raise a single, clear error so run() records it
            # as one failure per source rather than crashing the whole pipeline.
            raise RuntimeError(
                f"Playwright Chromium failed to launch ({exc!r}). "
                "On unsupported OS releases, run on Linux with a supported distro "
                "or install a system Chromium and point Playwright at it."
            ) from exc
        try:
            context = await browser.new_context(
                user_agent=user_agent,
                viewport={"width": viewport[0], "height": viewport[1]},
                locale="en-US",
            )
            # Trim some obvious automation tells. Not industrial-strength stealth,
            # just enough to clear casual bot checks; sites with serious detection
            # (proper fingerprinting) will still block us.
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = await context.new_page()
            yield page
        finally:
            await browser.close()


async def fetch_html(
    url: str,
    *,
    wait_for: Optional[str] = None,
    user_agent: Optional[str] = None,
    timeout_ms: int = 30000,
) -> str:
    """Single-shot helper: load a URL, optionally wait for a selector, return HTML."""
    async with chromium_page(user_agent=user_agent) as page:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        if wait_for:
            try:
                await page.wait_for_selector(wait_for, timeout=timeout_ms)
            except Exception as exc:
                logger.warning("wait_for_selector %r on %s failed: %s", wait_for, url, exc)
        # Tiny settle delay for any final render
        await asyncio.sleep(0.5)
        return await page.content()
