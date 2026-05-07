"""RidesharingDriver — static HTML, both Uber and Lyft national-level rates.

Two pages, one per service:
  https://www.ridesharingdriver.com/how-much-does-uber-cost/
  https://www.ridesharingdriver.com/how-much-does-lyft-cost-lyft-fare-estimator/

Each page has a single rate-card table with columns:
  <Tier> | Cost Per Mile | Cost Per Minute | Base Fare | Minimum Fare
There is no `booking fee` column and the data is presented as national-level
(no city), so we set city_text="National (US)" and Phase 3 decides whether to
use these as a fallback or omit them. The "Black" tier on the Lyft page maps
to Lyft Lux Black during normalization."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List

import httpx
from bs4 import BeautifulSoup

from farecompare.log import get_logger
from farecompare.scrapers.base import BaseScraper
from farecompare.scrapers.models import RawRateCardEntry
from farecompare.scrapers.parse import parse_dollar
from farecompare.scrapers.registry import register

logger = get_logger(__name__)

UBER_URL = "https://www.ridesharingdriver.com/how-much-does-uber-cost/"
LYFT_URL = "https://www.ridesharingdriver.com/how-much-does-lyft-cost-lyft-fare-estimator/"

NATIONAL_CITY = "National (US)"


def _service_for_url(url: str) -> str:
    return "Lyft" if "lyft" in url.lower() else "Uber"


def parse_ridesharingdriver(html: str, url: str) -> List[RawRateCardEntry]:
    """Pure-function parser — separate from the scraper class so tests can drive it
    directly with fixture HTML."""
    soup = BeautifulSoup(html, "html.parser")
    service = _service_for_url(url)
    now = datetime.now(timezone.utc)

    entries: List[RawRateCardEntry] = []
    for table in soup.find_all("table"):
        # Header row tells us which columns we have. Skip tables that aren't rate cards.
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        header_cells = [c.get_text(strip=True).lower() for c in rows[0].find_all(["th", "td"])]
        if "cost per mile" not in " ".join(header_cells):
            continue

        # Map columns to fields
        col_index: dict[str, int] = {}
        for i, h in enumerate(header_cells):
            if "per mile" in h:
                col_index["per_mile"] = i
            elif "per minute" in h or "per min" in h:
                col_index["per_minute"] = i
            elif "base fare" in h or "base" == h:
                col_index["base_fare"] = i
            elif "minimum" in h:
                col_index["minimum_fare"] = i

        for row in rows[1:]:
            cells = row.find_all(["th", "td"])
            if len(cells) < 2:
                continue
            tier_text = cells[0].get_text(strip=True)
            if not tier_text:
                continue

            def cell(field: str) -> float | None:
                idx = col_index.get(field)
                if idx is None or idx >= len(cells):
                    return None
                return parse_dollar(cells[idx].get_text(strip=True))

            entry = RawRateCardEntry(
                source="ridesharingdriver",
                source_url=url,
                scraped_at=now,
                city_text=NATIONAL_CITY,
                service_text=service,
                tier_text=tier_text,
                base_fare=cell("base_fare"),
                per_mile=cell("per_mile"),
                per_minute=cell("per_minute"),
                booking_fee=None,  # not present on RSD pages
                minimum_fare=cell("minimum_fare"),
                raw_text=row.get_text(" ", strip=True)[:300],
            )
            entries.append(entry)

        # First valid table is the rate card — second table on these pages is
        # an example-cost table we don't want.
        break

    return entries


@register
class RidesharingDriverScraper(BaseScraper):
    source_name = "ridesharingdriver"
    base_url = "https://www.ridesharingdriver.com/"

    async def list_pages(self) -> List[str]:
        return [UBER_URL, LYFT_URL]

    async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
        resp = await self.client.get(url)
        return parse_ridesharingdriver(resp.text, url)
