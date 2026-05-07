"""BaseScraper ABC and the shared run() orchestration.

Each source subclasses this and implements list_pages() and scrape_page().
The base class handles caching, polite throttling, failure isolation, and
the end-of-run summary."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import List, Optional

from farecompare.log import get_logger
from farecompare.scrapers.http import FetchError, PoliteClient, RobotsBlocked
from farecompare.scrapers.models import RawRateCardEntry, ScrapeSummary
from farecompare.scrapers.storage import RawStorage

logger = get_logger(__name__)


class BaseScraper(ABC):
    source_name: str = ""  # subclasses must set
    base_url: str = ""

    def __init__(self, client: Optional[PoliteClient] = None):
        if not self.source_name:
            raise RuntimeError(f"{type(self).__name__} must set source_name")
        self.client = client or PoliteClient()
        self.storage = RawStorage(self.source_name)

    # ---- subclass contract ----

    @abstractmethod
    async def list_pages(self) -> List[str]:
        """Return all URLs the scraper should visit."""

    @abstractmethod
    async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
        """Parse one page and return the raw entries it yielded."""

    # ---- orchestration ----

    async def run(self) -> ScrapeSummary:
        """Visit every page, skip cached, save fresh, log failures, summarise."""
        start = time.monotonic()
        summary = ScrapeSummary(source=self.source_name)

        try:
            urls = await self.list_pages()
        except Exception as exc:  # broad — protect the rest of the pipeline
            logger.error("[%s] list_pages failed: %r", self.source_name, exc)
            self.storage.record_failure(self.base_url or "<list_pages>", exc)
            summary.duration_seconds = time.monotonic() - start
            return summary

        summary.pages_total = len(urls)
        logger.info("[%s] %d pages to consider", self.source_name, len(urls))

        for url in urls:
            cached_path = self.storage.cached_file(url)
            if cached_path is not None:
                summary.pages_cached += 1
                logger.debug("[%s] cache hit %s", self.source_name, cached_path.name)
                continue

            try:
                entries = await self.scrape_page(url)
            except RobotsBlocked as exc:
                summary.pages_failed += 1
                logger.warning("[%s] robots-blocked %s", self.source_name, url)
                self.storage.record_failure(url, exc)
                continue
            except FetchError as exc:
                summary.pages_failed += 1
                logger.warning("[%s] fetch failed for %s: %s", self.source_name, url, exc)
                self.storage.record_failure(url, exc)
                continue
            except Exception as exc:  # broad: never crash the whole scrape
                summary.pages_failed += 1
                logger.exception("[%s] unexpected error scraping %s", self.source_name, url)
                self.storage.record_failure(url, exc)
                continue

            self.storage.save(url, entries)
            summary.pages_scraped += 1
            summary.entries_total += len(entries)

        summary.duration_seconds = time.monotonic() - start
        return summary
