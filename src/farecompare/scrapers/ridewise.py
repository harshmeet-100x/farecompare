"""RideWise — sitemap-driven, per-city rate cards for both Uber and Lyft.

Each city page at https://getridewise.com/us/{state}/{city} has a single
`Service / Base Fare / Per Mile / Per Min / Booking Fee / Minimum` table
with rows interleaving Uber, Lyft, and Taxi tiers. We drop the Taxi rows."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

from farecompare.log import get_logger
from farecompare.scrapers.base import BaseScraper
from farecompare.scrapers.models import RawRateCardEntry
from farecompare.scrapers.parse import parse_dollar
from farecompare.scrapers.registry import register

logger = get_logger(__name__)

SITEMAP_URL = "https://getridewise.com/sitemap.xml"
CITY_URL_RE = re.compile(r"/us/[a-z\-]+/[a-z\-]+/?$")


def _city_text_from_url(url: str) -> str:
    parts = url.rstrip("/").split("/")
    if len(parts) < 2:
        return url
    state = parts[-2].replace("-", " ").title()
    city = parts[-1].replace("-", " ").title()
    return f"{city}, {state}"


def parse_ridewise_city(html: str, url: str) -> List[RawRateCardEntry]:
    """Parser for one city page. The first <table> is the rate card; the
    second is surge multipliers we ignore for v1."""
    soup = BeautifulSoup(html, "html.parser")
    now = datetime.now(timezone.utc)
    city_text = _city_text_from_url(url)

    entries: List[RawRateCardEntry] = []
    tables = soup.find_all("table")
    if not tables:
        return entries

    table = tables[0]
    rows = table.find_all("tr")
    if len(rows) < 2:
        return entries

    header_cells = [c.get_text(strip=True).lower() for c in rows[0].find_all(["th", "td"])]
    col_index: dict[str, int] = {}
    for i, h in enumerate(header_cells):
        if "service" in h or "tier" in h:
            col_index["tier"] = i
        elif "base" in h:
            col_index["base_fare"] = i
        elif "per mile" in h:
            col_index["per_mile"] = i
        elif "per min" in h:
            col_index["per_minute"] = i
        elif "booking" in h:
            col_index["booking_fee"] = i
        elif "minimum" in h or "min" == h:
            col_index["minimum_fare"] = i

    if "tier" not in col_index:
        col_index["tier"] = 0  # service column is first when header is empty

    for row in rows[1:]:
        cells = row.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        tier_text = cells[col_index["tier"]].get_text(strip=True)
        if not tier_text:
            continue

        # Skip taxi rows — out of scope for v1
        if tier_text.lower().startswith("taxi"):
            continue

        # Service inferred from tier name. Lyft tiers contain "Lyft"; everything
        # else here is Uber on RideWise.
        service = "Lyft" if tier_text.lower().startswith("lyft") else "Uber"

        def cell(field: str) -> float | None:
            idx = col_index.get(field)
            if idx is None or idx >= len(cells):
                return None
            return parse_dollar(cells[idx].get_text(strip=True))

        entries.append(
            RawRateCardEntry(
                source="ridewise",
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


def parse_ridewise_sitemap(xml: str) -> List[str]:
    """Return only city URLs from the sitemap, skipping blog and meta pages."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        logger.warning("could not parse RideWise sitemap: %s", exc)
        return []

    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls: List[str] = []
    for loc in root.findall(".//s:url/s:loc", ns):
        url = (loc.text or "").strip()
        if CITY_URL_RE.search(url):
            urls.append(url)
    return urls


@register
class RideWiseScraper(BaseScraper):
    source_name = "ridewise"
    base_url = "https://getridewise.com/"

    async def list_pages(self) -> List[str]:
        resp = await self.client.get(SITEMAP_URL)
        urls = parse_ridewise_sitemap(resp.text)
        logger.info("[ridewise] sitemap returned %d city URLs", len(urls))
        return urls

    async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
        resp = await self.client.get(url)
        return parse_ridewise_city(resp.text, url)
