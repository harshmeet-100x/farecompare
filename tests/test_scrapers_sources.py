"""Per-source parser tests — drive the pure-function parsers with fixture HTML.

Fixtures live under tests/fixtures/<source>/ and were captured from the live
sites at PoC build time. We assert specific values from those captures so a
parser regression caused by a reshuffled column or selector lights up here."""

from __future__ import annotations

from pathlib import Path

import pytest

from farecompare.scrapers.ridesharingdriver import (
    LYFT_URL,
    UBER_URL,
    parse_ridesharingdriver,
)
from farecompare.scrapers.ridewise import (
    parse_ridewise_city,
    parse_ridewise_sitemap,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _read(rel: str) -> str:
    return (FIXTURES / rel).read_text(encoding="utf-8")


# ---------- RidesharingDriver ----------


def test_rsd_parses_uber_table():
    html = _read("ridesharingdriver/uber-cost.html")
    entries = parse_ridesharingdriver(html, UBER_URL)
    assert len(entries) >= 4
    tier_names = {e.tier_text for e in entries}
    assert "Uber X" in tier_names
    assert "Uber XL" in tier_names

    uber_x = next(e for e in entries if e.tier_text == "Uber X")
    assert uber_x.service_text == "Uber"
    assert uber_x.source == "ridesharingdriver"
    assert uber_x.city_text == "National (US)"
    # Captured values from the live site at PoC build time
    assert uber_x.per_mile == 1.00
    assert uber_x.per_minute == 0.24
    assert uber_x.minimum_fare == 9.06


def test_rsd_parses_lyft_table():
    html = _read("ridesharingdriver/lyft-cost.html")
    entries = parse_ridesharingdriver(html, LYFT_URL)
    assert len(entries) >= 4
    tier_names = {e.tier_text for e in entries}
    assert "Lyft" in tier_names or "Lyft Standard" in tier_names
    assert "Lyft XL" in tier_names

    standard = next(e for e in entries if e.tier_text in ("Lyft", "Lyft Standard"))
    assert standard.service_text == "Lyft"
    assert standard.per_mile == 1.10
    assert standard.per_minute == 0.18


def test_rsd_only_parses_first_rate_table():
    """The Uber page has a second 'example cost' table — parser must skip it."""
    html = _read("ridesharingdriver/uber-cost.html")
    entries = parse_ridesharingdriver(html, UBER_URL)
    # If the second table got picked up we'd see entries with weird "$8-$10"-style values
    assert all(e.per_mile is None or e.per_mile < 100 for e in entries)
    assert all(e.tier_text != "X" for e in entries)  # 2nd table has bare "X" rows


# ---------- RideWise ----------


def test_ridewise_parses_san_francisco_city():
    html = _read("ridewise/san-francisco.html")
    url = "https://getridewise.com/us/california/san-francisco"
    entries = parse_ridewise_city(html, url)

    assert len(entries) >= 6  # at least 4 Uber + 3 Lyft tiers (taxi excluded)
    tier_names = {e.tier_text for e in entries}
    assert "UberX" in tier_names
    assert "Lyft Standard" in tier_names
    assert all(e.city_text == "San Francisco, California" for e in entries)
    assert all(e.source == "ridewise" for e in entries)

    # Specific values from the captured page
    uber_x = next(e for e in entries if e.tier_text == "UberX")
    assert uber_x.service_text == "Uber"
    assert uber_x.base_fare == 2.20
    assert uber_x.per_mile == 1.55
    assert uber_x.per_minute == 0.30
    assert uber_x.booking_fee == 2.45
    assert uber_x.minimum_fare == 7.50

    lyft_std = next(e for e in entries if e.tier_text == "Lyft Standard")
    assert lyft_std.service_text == "Lyft"
    assert lyft_std.base_fare == 2.00


def test_ridewise_skips_taxi_rows():
    html = _read("ridewise/san-francisco.html")
    entries = parse_ridewise_city(
        html, "https://getridewise.com/us/california/san-francisco"
    )
    assert all(not e.tier_text.lower().startswith("taxi") for e in entries)


def test_ridewise_sitemap_returns_only_city_urls():
    xml = _read("ridewise/sitemap.xml")
    urls = parse_ridewise_sitemap(xml)
    assert len(urls) >= 5
    assert all("/us/" in u for u in urls)
    assert all("/blog/" not in u for u in urls)
    # Spot-check a known city URL
    assert any(u.endswith("/san-francisco") for u in urls)


def test_ridewise_sitemap_robust_to_malformed_xml():
    assert parse_ridewise_sitemap("<not xml") == []


# ---------- Registry ----------


def test_registry_has_all_five_sources():
    """The user explicitly required Lyft as a first-class source alongside Uber."""
    from farecompare.scrapers import names

    registered = set(names())
    assert {
        "ridesharingdriver",
        "ridewise",
        "rideguru",
        "uber_newsroom",
        "lyft_newsroom",
    }.issubset(registered)


def test_registry_get_unknown_raises():
    from farecompare.scrapers.registry import get

    with pytest.raises(KeyError):
        get("not-a-real-source")
