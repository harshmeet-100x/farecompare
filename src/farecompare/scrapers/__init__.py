"""Scraping engine — sources auto-register when this package is imported."""

# Import each source module so its @register decorator runs.
from farecompare.scrapers import (  # noqa: F401
    lyft_newsroom,
    rideguru,
    ridesharingdriver,
    ridewise,
    uber_newsroom,
)
from farecompare.scrapers.base import BaseScraper  # noqa: F401
from farecompare.scrapers.models import RawRateCardEntry, ScrapeSummary  # noqa: F401
from farecompare.scrapers.registry import REGISTRY, get, names  # noqa: F401
