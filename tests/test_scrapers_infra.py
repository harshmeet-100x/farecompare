"""Tests for the polite-scraping infrastructure.

Sources themselves get tested with HTML fixtures in tests/test_scrapers_<name>.py."""

from __future__ import annotations

import asyncio
import time

import pytest

from farecompare.scrapers.http import PoliteClient, USER_AGENTS
from farecompare.scrapers.models import RawRateCardEntry
from farecompare.scrapers.parse import (
    BASE_FARE_RE,
    extract_fares_from_text,
    parse_dollar,
)
from farecompare.scrapers.storage import RawStorage, url_slug


# ---------- parse helpers ----------


def test_extract_fares_from_text_uber_style_prose():
    text = "UberX in San Francisco: base fare $2.20, $1.25 per mile, $0.34 per minute, booking fee $2.55, minimum fare $7.99."
    out = extract_fares_from_text(text)
    assert out == {
        "base_fare": 2.20,
        "per_mile": 1.25,
        "per_minute": 0.34,
        "booking_fee": 2.55,
        "minimum_fare": 7.99,
    }


def test_extract_fares_handles_partial_data():
    text = "Lyft Standard: $1.10/mi, $0.22/min."
    out = extract_fares_from_text(text)
    assert out["per_mile"] == 1.10
    assert out["per_minute"] == 0.22
    assert out["base_fare"] is None
    assert out["minimum_fare"] is None


def test_parse_dollar_variants():
    assert parse_dollar("$1.25") == 1.25
    assert parse_dollar("1.25") == 1.25
    assert parse_dollar("$1.25/mi") == 1.25
    assert parse_dollar(" — ") is None
    assert parse_dollar(None) is None


def test_base_fare_regex_doesnt_eat_per_mile_value():
    """Regression: a sloppy regex grabs the per-mile $1.25 as the base fare."""
    text = "$1.25 per mile, $0.30 per minute"
    assert BASE_FARE_RE.search(text) is None


# ---------- storage / resumability ----------


def test_url_slug_is_deterministic_and_unique():
    a = url_slug("https://ride.guru/cities/san-francisco")
    b = url_slug("https://ride.guru/cities/san-francisco")
    c = url_slug("https://ride.guru/cities/oakland")
    assert a == b
    assert a != c
    assert "san-francisco" in a


def test_save_and_reload_roundtrip(isolated_data_dir):
    storage = RawStorage("test_source")
    entry = RawRateCardEntry(
        source="test_source",
        source_url="https://example.com/test",
        scraped_at="2026-05-07T12:00:00",
        city_text="San Francisco, CA",
        service_text="Uber",
        tier_text="UberX",
        base_fare=2.20,
        per_mile=1.25,
    )
    storage.save("https://example.com/test", [entry])
    loaded = storage.all_entries()
    assert len(loaded) == 1
    assert loaded[0].tier_text == "UberX"
    assert loaded[0].per_mile == 1.25


def test_cached_file_within_window_returns_path(isolated_data_dir):
    storage = RawStorage("test_source")
    entry = RawRateCardEntry(
        source="test_source",
        source_url="https://example.com/test",
        scraped_at="2026-05-07T12:00:00",
        city_text="X",
        service_text="Uber",
        tier_text="UberX",
    )
    storage.save("https://example.com/test", [entry])
    assert storage.cached_file("https://example.com/test") is not None
    assert storage.cached_file("https://example.com/other") is None


def test_record_failure_appends_jsonl(isolated_data_dir):
    storage = RawStorage("test_source")
    storage.record_failure("https://example.com/a", RuntimeError("boom"))
    storage.record_failure("https://example.com/b", ValueError("oops"))
    lines = storage.failures_path.read_text().strip().split("\n")
    assert len(lines) == 2
    assert "RuntimeError" in lines[0]
    assert "ValueError" in lines[1]


# ---------- polite throttling ----------


async def test_throttle_enforces_per_host_minimum_interval():
    client = PoliteClient(min_interval_seconds=0.2)
    host = "https://example.com"
    start = time.monotonic()
    # Three back-to-back throttle calls on the same host should take >= 2 * 0.2s
    await client._throttle(host)
    await client._throttle(host)
    await client._throttle(host)
    elapsed = time.monotonic() - start
    assert elapsed >= 0.4 - 0.05  # tiny tolerance for sleep granularity


async def test_throttle_independent_per_host():
    """Two different hosts shouldn't block each other."""
    client = PoliteClient(min_interval_seconds=0.5)
    start = time.monotonic()
    await asyncio.gather(
        client._throttle("https://a.example.com"),
        client._throttle("https://b.example.com"),
    )
    elapsed = time.monotonic() - start
    assert elapsed < 0.2


def test_user_agent_pool_realistic():
    assert len(USER_AGENTS) >= 5
    assert all("Mozilla" in ua for ua in USER_AGENTS)
