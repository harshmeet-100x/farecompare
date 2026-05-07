"""Uber Newsroom + city pages — bot-detected behind 406, Playwright-only.

Strategy from the prompt:
1. Scan the newsroom for posts whose titles include "rate" or "fare".
2. Also scrape `uber.com/global/en/r/cities/`.
3. Inside each page, prefer `<table>` extraction; fall back to regex on prose
   for "$X.XX per mile" patterns.

Plain httpx requests get HTTP 406 from Uber's infrastructure, so this scraper
uses the Playwright client. On hosts without a working Chromium it records a
single failure and yields zero entries — the rest of the pipeline keeps going."""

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

NEWSROOM_INDEX = "https://www.uber.com/newsroom/"
CITIES_INDEX = "https://www.uber.com/global/en/r/cities/"
TITLE_KEYWORDS = ("rate", "fare", "pricing")


def _extract_post_links(html: str, base: str) -> list[str]:
    """Return newsroom post URLs whose titles look rate-related."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        title = a.get_text(" ", strip=True).lower()
        if any(kw in title for kw in TITLE_KEYWORDS):
            full = urljoin(base, href)
            if "uber.com" in full and full not in out:
                out.append(full)
    return out


def _extract_city_links(html: str, base: str) -> list[str]:
    """Return city-page URLs from the cities index."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urljoin(base, href)
        # Pattern: /global/en/r/cities/<city-slug>/
        if re.search(r"/r/cities/[a-z\-]+/?$", full) and full not in seen:
            seen.add(full)
            out.append(full)
    return out


def parse_uber_page(html: str, url: str) -> List[RawRateCardEntry]:
    """Parse rate-card data from a single Uber page.

    City inferred from URL slug. Service is always 'Uber' here. Tier inferred
    from per-row text or table caption."""
    soup = BeautifulSoup(html, "html.parser")
    now = datetime.now(timezone.utc)
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    city_text = slug.replace("-", " ").title() if "/cities/" in url else "United States"

    entries: List[RawRateCardEntry] = []

    # 1. Try structured tables first
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        header = " ".join(c.get_text(strip=True).lower() for c in rows[0].find_all(["th", "td"]))
        if "per mile" not in header and "per minute" not in header:
            continue

        col_index: dict[str, int] = {}
        cells_h = rows[0].find_all(["th", "td"])
        for i, c in enumerate(cells_h):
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
                    source="uber_newsroom",
                    source_url=url,
                    scraped_at=now,
                    city_text=city_text,
                    service_text="Uber",
                    tier_text=tier_text,
                    base_fare=cell("base_fare"),
                    per_mile=cell("per_mile"),
                    per_minute=cell("per_minute"),
                    booking_fee=cell("booking_fee"),
                    minimum_fare=cell("minimum_fare"),
                    raw_text=row.get_text(" ", strip=True)[:300],
                )
            )

    # 2. Fall back to prose regex if no table data found
    if not entries:
        text = soup.get_text(" ", strip=True)
        fields = extract_fares_from_text(text)
        if any(v is not None for v in fields.values()):
            entries.append(
                RawRateCardEntry(
                    source="uber_newsroom",
                    source_url=url,
                    scraped_at=now,
                    city_text=city_text,
                    service_text="Uber",
                    tier_text="UberX",  # newsroom posts almost always reference base UberX
                    raw_text=text[:500],
                    **fields,
                )
            )

    return entries


@register
class UberNewsroomScraper(BaseScraper):
    source_name = "uber_newsroom"
    base_url = "https://www.uber.com/"

    async def list_pages(self) -> List[str]:
        urls: list[str] = []
        for index in (NEWSROOM_INDEX, CITIES_INDEX):
            try:
                html = await fetch_html(index, timeout_ms=20000)
            except Exception as exc:
                logger.warning("[uber_newsroom] index %s failed: %s", index, exc)
                continue
            urls.extend(_extract_post_links(html, index))
            urls.extend(_extract_city_links(html, index))
        # Dedup, preserve order
        seen = set()
        deduped = [u for u in urls if not (u in seen or seen.add(u))]
        logger.info("[uber_newsroom] %d candidate pages", len(deduped))
        return deduped

    async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
        html = await fetch_html(url, timeout_ms=25000)
        return parse_uber_page(html, url)
