"""RideGuru — JS-rendered, Cloudflare-protected. Playwright-only.

The plain RideGuru homepage returns 403 to httpx (TLS-fingerprint detection).
The JS-rendered city pages have a single rate-card table per service with
columns including base, per-mile, per-minute, booking fee, and minimum.

The list_pages() implementation tries the documented index URLs and walks
links matching `/cities/<slug>` pattern. If RideGuru changes their URL
scheme, list_pages() returns empty and the scraper records that as a
single high-level failure rather than crashing."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from farecompare.log import get_logger
from farecompare.scrapers.base import BaseScraper
from farecompare.scrapers.models import RawRateCardEntry
from farecompare.scrapers.parse import parse_dollar
from farecompare.scrapers.playwright_client import fetch_html
from farecompare.scrapers.registry import register

logger = get_logger(__name__)

BASE_URL = "https://ride.guru/"
# RideGuru's URL structure has shifted; we try several candidate index pages.
INDEX_CANDIDATES = [
    "https://ride.guru/cities",
    "https://ride.guru/cms/cities",
    "https://ride.guru/",
]
CITY_LINK_RE = re.compile(r"^/cities/[a-z\-]+/?$|^/(content|cms)/cities/[a-z\-]+/?$", re.IGNORECASE)


def parse_rideguru_city(html: str, url: str) -> List[RawRateCardEntry]:
    """Parse a RideGuru city page. Tables are typically grouped per service."""
    soup = BeautifulSoup(html, "html.parser")
    now = datetime.now(timezone.utc)

    # City inferred from URL slug
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    city_text = slug.replace("-", " ").title()

    entries: List[RawRateCardEntry] = []
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue

        header_cells = [c.get_text(strip=True).lower() for c in rows[0].find_all(["th", "td"])]
        header_blob = " ".join(header_cells)
        if "per mile" not in header_blob and "per minute" not in header_blob:
            continue

        col_index: dict[str, int] = {}
        for i, h in enumerate(header_cells):
            if "service" in h or "tier" in h or "type" in h:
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

        # Service is sometimes in a caption or preceding header — fall back to tier text.
        caption = (table.find("caption") or table.find_previous(["h2", "h3"]))
        caption_text = caption.get_text(" ", strip=True).lower() if caption else ""

        for row in rows[1:]:
            cells = row.find_all(["th", "td"])
            if len(cells) < 2:
                continue
            tier_text = cells[col_index["tier"]].get_text(strip=True)
            if not tier_text:
                continue

            tier_lower = tier_text.lower()
            if "lyft" in tier_lower or "lyft" in caption_text:
                service = "Lyft"
            elif "uber" in tier_lower or "uber" in caption_text:
                service = "Uber"
            else:
                # Skip rows we can't confidently attribute
                continue

            def cell(field: str) -> float | None:
                idx = col_index.get(field)
                if idx is None or idx >= len(cells):
                    return None
                return parse_dollar(cells[idx].get_text(strip=True))

            entries.append(
                RawRateCardEntry(
                    source="rideguru",
                    source_url=url,
                    scraped_at=now,
                    city_text=city_text,
                    service_text=service,
                    tier_text=tier_text,
                    base_fare=cell("base_fare"),
                    per_mile=cell("per_mile"),
                    per_minute=cell("per_minute"),
                    booking_fee=cell("booking_fee"),
                    minimum_fare=cell("minimum_fare"),
                    raw_text=row.get_text(" ", strip=True)[:300],
                )
            )

    return entries


def find_city_links(html: str, base: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if CITY_LINK_RE.match(href):
            full = urljoin(base, href).rstrip("/")
            if full not in seen:
                seen.add(full)
                out.append(full)
    return out


@register
class RideGuruScraper(BaseScraper):
    source_name = "rideguru"
    base_url = BASE_URL

    async def list_pages(self) -> List[str]:
        for candidate in INDEX_CANDIDATES:
            try:
                html = await fetch_html(candidate, timeout_ms=20000)
            except Exception as exc:
                logger.warning("[rideguru] index fetch failed for %s: %s", candidate, exc)
                continue
            links = find_city_links(html, candidate)
            if links:
                logger.info("[rideguru] index %s yielded %d city links", candidate, len(links))
                return links
        logger.warning("[rideguru] no working index page found — returning empty list")
        return []

    async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
        html = await fetch_html(url, wait_for="table", timeout_ms=25000)
        return parse_rideguru_city(html, url)
