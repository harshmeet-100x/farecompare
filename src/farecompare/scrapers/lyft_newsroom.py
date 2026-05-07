"""Lyft Newsroom — counterpart to UberNewsroomScraper.

The user explicitly asked for Lyft as a first-class source alongside Uber, so
this is parallel in shape to uber_newsroom.py: scan a few index pages for
rate-related posts/city pages, parse tables first, prose-regex fallback.

Plain httpx requests get blocked, so we go through Playwright. Same
graceful-failure behavior on hosts without Chromium."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from farecompare.log import get_logger
from farecompare.scrapers.base import BaseScraper
from farecompare.scrapers.models import RawRateCardEntry
from farecompare.scrapers.parse import extract_fares_from_text, parse_dollar
from farecompare.scrapers.playwright_client import fetch_html
from farecompare.scrapers.registry import register

logger = get_logger(__name__)

NEWSROOM_INDEX = "https://www.lyft.com/blog"
CITIES_INDEX = "https://www.lyft.com/rider"
HELP_INDEX = "https://help.lyft.com/hc/en-us"
TITLE_KEYWORDS = ("rate", "fare", "pricing", "price")


def _extract_links(html: str, base: str, host_must_contain: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        title = a.get_text(" ", strip=True).lower()
        if not any(kw in title for kw in TITLE_KEYWORDS):
            continue
        full = urljoin(base, href)
        if host_must_contain in full and full not in seen:
            seen.add(full)
            out.append(full)
    return out


def parse_lyft_page(html: str, url: str) -> List[RawRateCardEntry]:
    """Parse a single Lyft page. Mirrors parse_uber_page in shape."""
    soup = BeautifulSoup(html, "html.parser")
    now = datetime.now(timezone.utc)

    # Lyft city slugs sometimes appear at the end of the URL.
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    city_text = slug.replace("-", " ").title() if "/cities/" in url or re.search(r"-\w+$", slug) else "United States"

    entries: List[RawRateCardEntry] = []

    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        header = " ".join(c.get_text(strip=True).lower() for c in rows[0].find_all(["th", "td"]))
        if "per mile" not in header and "per minute" not in header:
            continue

        col_index: dict[str, int] = {}
        for i, c in enumerate(rows[0].find_all(["th", "td"])):
            h = c.get_text(strip=True).lower()
            if "tier" in h or "service" in h or "type" in h:
                col_index["tier"] = i
            elif "base" in h:
                col_index["base_fare"] = i
            elif "per mile" in h:
                col_index["per_mile"] = i
            elif "per min" in h:
                col_index["per_minute"] = i
            elif "booking" in h:
                col_index["booking_fee"] = i
            elif "minimum" in h:
                col_index["minimum_fare"] = i
        col_index.setdefault("tier", 0)

        for row in rows[1:]:
            cells = row.find_all(["th", "td"])
            if len(cells) < 2:
                continue
            tier_text = cells[col_index["tier"]].get_text(strip=True)
            if not tier_text:
                continue

            def cell(field: str) -> float | None:
                idx = col_index.get(field)
                if idx is None or idx >= len(cells):
                    return None
                return parse_dollar(cells[idx].get_text(strip=True))

            entries.append(
                RawRateCardEntry(
                    source="lyft_newsroom",
                    source_url=url,
                    scraped_at=now,
                    city_text=city_text,
                    service_text="Lyft",
                    tier_text=tier_text,
                    base_fare=cell("base_fare"),
                    per_mile=cell("per_mile"),
                    per_minute=cell("per_minute"),
                    booking_fee=cell("booking_fee"),
                    minimum_fare=cell("minimum_fare"),
                    raw_text=row.get_text(" ", strip=True)[:300],
                )
            )

    if not entries:
        text = soup.get_text(" ", strip=True)
        fields = extract_fares_from_text(text)
        if any(v is not None for v in fields.values()):
            entries.append(
                RawRateCardEntry(
                    source="lyft_newsroom",
                    source_url=url,
                    scraped_at=now,
                    city_text=city_text,
                    service_text="Lyft",
                    tier_text="Lyft Standard",
                    raw_text=text[:500],
                    **fields,
                )
            )

    return entries


@register
class LyftNewsroomScraper(BaseScraper):
    source_name = "lyft_newsroom"
    base_url = "https://www.lyft.com/"

    async def list_pages(self) -> List[str]:
        urls: list[str] = []
        for index in (NEWSROOM_INDEX, CITIES_INDEX, HELP_INDEX):
            try:
                html = await fetch_html(index, timeout_ms=20000)
            except Exception as exc:
                logger.warning("[lyft_newsroom] index %s failed: %s", index, exc)
                continue
            urls.extend(_extract_links(html, index, "lyft.com"))
        seen = set()
        deduped = [u for u in urls if not (u in seen or seen.add(u))]
        logger.info("[lyft_newsroom] %d candidate pages", len(deduped))
        return deduped

    async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
        html = await fetch_html(url, timeout_ms=25000)
        return parse_lyft_page(html, url)
