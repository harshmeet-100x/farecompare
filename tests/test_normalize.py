"""Tests for Phase 3: tier mapping, reconciliation, weighted median, and the
end-to-end normalizer driven against hand-crafted raw entries with known
expected outcomes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from farecompare.data.cities import is_national, make_city_id
from farecompare.data.reconcile import (
    WEIGHT_AGED,
    WEIGHT_FRESH,
    WEIGHT_STALE,
    age_days,
    confidence_label,
    reconcile,
    recency_weight,
    weighted_median,
)
from farecompare.data.tiers import (
    CANONICAL_TIERS,
    display_name,
    map_tier,
    service_for,
)
from farecompare.scrapers.models import RawRateCardEntry


def _entry(**overrides) -> RawRateCardEntry:
    base = dict(
        source="test",
        source_url="https://example.com/test",
        scraped_at=datetime.now(timezone.utc),
        city_text="San Francisco, CA",
        service_text="Uber",
        tier_text="UberX",
        base_fare=2.20,
        per_mile=1.50,
        per_minute=0.30,
        booking_fee=2.55,
        minimum_fare=7.99,
    )
    base.update(overrides)
    return RawRateCardEntry(**base)


# ---------- tier mapping ----------


@pytest.mark.parametrize(
    "tier_text,service,expected",
    [
        ("UberX", "Uber", "uber_x"),
        ("Uber X", "Uber", "uber_x"),
        ("uber-x", "Uber", "uber_x"),
        ("uberx", "Uber", "uber_x"),
        ("UberXL", "Uber", "uber_xl"),
        ("Uber XL", "Uber", "uber_xl"),
        ("Uber Comfort", "Uber", "uber_comfort"),
        ("Uber Comfort Electric", "Uber", "uber_comfort"),
        ("Uber Black", "Uber", "uber_black"),
        ("Black", "Uber", "uber_black"),
        ("Black SUV", "Uber", "uber_black_suv"),
        ("Lyft", "Lyft", "lyft_standard"),
        ("Lyft Standard", "Lyft", "lyft_standard"),
        ("Standard Lyft", "Lyft", "lyft_standard"),
        ("Lyft XL", "Lyft", "lyft_xl"),
        ("Lyft Lux", "Lyft", "lyft_lux"),
        ("Black", "Lyft", "lyft_lux_black"),  # ambiguous: Lyft "Black" is Lyft Lux Black
        ("Lux Black XL", "Lyft", "lyft_lux_black_xl"),
    ],
)
def test_map_tier_known_aliases(tier_text, service, expected):
    assert map_tier(tier_text, service) == expected


def test_map_tier_returns_none_for_unknown():
    assert map_tier("Some Future Tier", "Uber") is None
    assert map_tier("", "Uber") is None
    assert map_tier("UberX", "") is None


def test_map_tier_uses_service_to_disambiguate_black():
    """Critical: 'Black' on a Uber page is uber_black, on a Lyft page lyft_lux_black."""
    assert map_tier("Black", "Uber") == "uber_black"
    assert map_tier("Black", "Lyft") == "lyft_lux_black"


def test_canonical_tiers_set_matches_prompt():
    expected = {
        "uber_x", "uber_xl", "uber_comfort", "uber_black", "uber_black_suv",
        "uber_pet", "uber_wav",
        "lyft_standard", "lyft_xl", "lyft_lux", "lyft_lux_black", "lyft_lux_black_xl",
    }
    assert CANONICAL_TIERS == expected


def test_service_for_canonical():
    assert service_for("uber_x") == "uber"
    assert service_for("lyft_lux_black_xl") == "lyft"
    with pytest.raises(ValueError):
        service_for("unknown_tier")


def test_display_name_falls_back_to_id():
    assert display_name("uber_x") == "Uber X"
    assert display_name("not_a_tier") == "not_a_tier"


# ---------- city helpers ----------


def test_make_city_id_quantizes_to_2dp():
    assert make_city_id(37.7793, -122.4193) == "city_37.78_-122.42"
    # Two cities ~500 m apart should hit the same id (rounding tolerance)
    assert make_city_id(37.7793, -122.4193) == make_city_id(37.7821, -122.4181)


def test_is_national_recognises_rsd_marker():
    assert is_national("National (US)")
    assert is_national("national")
    assert is_national("United States")
    assert not is_national("San Francisco, CA")


# ---------- recency weighting ----------


def test_recency_weights_by_age():
    now = datetime.now(timezone.utc)
    fresh = now - timedelta(days=5)
    aged = now - timedelta(days=60)
    stale = now - timedelta(days=400)
    assert recency_weight(fresh, now=now) == WEIGHT_FRESH
    assert recency_weight(aged, now=now) == WEIGHT_AGED
    assert recency_weight(stale, now=now) == WEIGHT_STALE


def test_age_days_handles_naive_datetime():
    """A scraped_at without tzinfo should still resolve cleanly."""
    naive = datetime.now() - timedelta(days=10)
    assert 9 <= age_days(naive) <= 11


# ---------- weighted median ----------


def test_weighted_median_collapses_to_plain_median_with_equal_weights():
    pairs = [(1.0, 1.0), (2.0, 1.0), (3.0, 1.0), (4.0, 1.0), (5.0, 1.0)]
    # 5-element odd-length: lower-median is the 3rd (3.0) since cumulative ≥ T/2 at 3.0
    assert weighted_median(pairs) == 3.0


def test_weighted_median_pulls_toward_higher_weight():
    """One fresh reading at 1.0 should win over two stale readings at 5.0."""
    pairs = [(1.0, 1.0), (5.0, 0.2), (5.0, 0.2)]
    # Total weight 1.4; target 0.7. After 1.0 cumulative is 1.0 >= 0.7 → median 1.0.
    assert weighted_median(pairs) == 1.0


def test_weighted_median_single_value():
    assert weighted_median([(7.5, 1.0)]) == 7.5


def test_weighted_median_empty_raises():
    with pytest.raises(ValueError):
        weighted_median([])


# ---------- confidence buckets ----------


def test_confidence_single_source_is_medium():
    assert confidence_label(0.05, source_count=1) == "medium"
    # Single-source with what would otherwise be "high" still capped at medium
    assert confidence_label(0.0, source_count=1) == "medium"


def test_confidence_multi_source_buckets():
    assert confidence_label(0.05, source_count=3) == "high"
    assert confidence_label(0.20, source_count=3) == "medium"
    assert confidence_label(0.45, source_count=3) == "low"


def test_confidence_at_bucket_boundaries():
    # < 10% high, 10-30% medium, > 30% low
    assert confidence_label(0.099, source_count=2) == "high"
    assert confidence_label(0.10, source_count=2) == "medium"
    assert confidence_label(0.30, source_count=2) == "medium"
    assert confidence_label(0.301, source_count=2) == "low"


# ---------- reconcile() end-to-end ----------


def test_reconcile_single_source_marks_medium_confidence():
    result = reconcile([_entry()])
    assert result["confidence"] == "medium"
    assert result["source_count"] == 1
    assert result["fields"]["base_fare"] == 2.20
    assert result["stale"] is False


def test_reconcile_multi_source_takes_median_and_high_confidence():
    a = _entry(source_url="https://a.example.com", base_fare=2.00, per_mile=1.40)
    b = _entry(source_url="https://b.example.com", base_fare=2.20, per_mile=1.50)
    c = _entry(source_url="https://c.example.com", base_fare=2.40, per_mile=1.60)
    result = reconcile([a, b, c])
    assert result["fields"]["base_fare"] == 2.20  # plain median of equal-weight readings
    assert result["fields"]["per_mile"] == 1.50
    assert result["source_count"] == 3
    # Spread on base: (2.4 - 2.0) / 2.2 ≈ 18% → medium, not high
    assert result["confidence"] == "medium"


def test_reconcile_low_confidence_when_disagreement_high():
    a = _entry(source_url="https://a.com", base_fare=2.00)
    b = _entry(source_url="https://b.com", base_fare=4.00)
    result = reconcile([a, b])
    # Spread (4-2)/3 = 67% → low
    assert result["confidence"] == "low"


def test_reconcile_marks_stale_when_an_entry_is_old():
    now = datetime.now(timezone.utc)
    fresh = _entry(source_url="https://fresh.com", scraped_at=now)
    ancient = _entry(
        source_url="https://ancient.com",
        scraped_at=now - timedelta(days=400),
    )
    result = reconcile([fresh, ancient], now=now)
    assert result["stale"] is True


def test_reconcile_returns_none_when_no_field_data():
    blank = _entry(
        base_fare=None, per_mile=None, per_minute=None,
        booking_fee=None, minimum_fare=None,
    )
    assert reconcile([blank]) is None


def test_reconcile_collects_unique_source_urls_sorted():
    a = _entry(source_url="https://b.example.com")
    b = _entry(source_url="https://a.example.com")
    c = _entry(source_url="https://b.example.com")  # duplicate
    result = reconcile([a, b, c])
    assert result["sources"] == ["https://a.example.com", "https://b.example.com"]
