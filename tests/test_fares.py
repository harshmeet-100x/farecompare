"""Phase 4 tests: fare formula, peak-hour detection, range widening, edge
cases. The end-to-end estimate_fare() test mocks geocode + route so it
doesn't hit Nominatim/OSRM."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from farecompare.data.models import RateCard
from farecompare.fares import (
    FareEstimateResult,
    FareEstimationError,
    estimate_fare,
)
from farecompare.fares.estimator import (
    CITY_BOUNDARY_MILES,
    COVERAGE_MILES,
    NON_PEAK_HIGH,
    NON_PEAK_LOW,
    PEAK_HIGH,
    card_age_days,
    compute_fare,
    widen_range,
)
from farecompare.fares.peak import is_peak_hour
from farecompare.fares.store import (
    city_centroid,
    closest_covered_city,
    haversine_miles,
    reset_cache,
)
from farecompare.routing import Coordinates, RouteResult


@pytest.fixture
def sf_uberx_card() -> RateCard:
    return RateCard(
        city_id="city_37.78_-122.42",
        city_name="San Francisco",
        state="California",
        service="uber",
        tier="uber_x",
        base_fare=2.20,
        per_mile=1.55,
        per_minute=0.30,
        booking_fee=2.45,
        minimum_fare=7.50,
        sources=["https://getridewise.com/us/california/san-francisco"],
        confidence="medium",
        stale=False,
        last_updated=datetime.now(timezone.utc),
    )


# ---------- formula ----------


def test_compute_fare_matches_manual_calculation(sf_uberx_card):
    # 5 mi, 15 min: 2.20 + (1.55 * 5) + (0.30 * 15) + 2.45 = 16.90
    assert compute_fare(sf_uberx_card, miles=5.0, minutes=15.0) == pytest.approx(16.90)


def test_compute_fare_floors_at_minimum(sf_uberx_card):
    # 0.5 mi, 2 min: 2.20 + 0.78 + 0.60 + 2.45 = 6.03 → bumped to 7.50 minimum
    assert compute_fare(sf_uberx_card, miles=0.5, minutes=2.0) == 7.50


def test_compute_fare_novato_to_sf_27mi_44min(sf_uberx_card):
    """Spot-check against the prompt's reference Novato→SF UberX example.
    With these rate-card values the formula gives ~$59.80; actual was $77.95.
    The 23% gap is real — explained by Golden Gate Bridge tolls (~$9), peak
    surge, taxes, and rate-card drift. The PoC's accuracy goal is 10–15%
    in non-surge conditions, validated in the Final phase, not here."""
    point = compute_fare(sf_uberx_card, miles=27.3, minutes=44.0)
    assert 55 < point < 65, f"sanity: expected $55–65 ballpark, got ${point:.2f}"


# ---------- range widening ----------


def test_widen_range_non_peak_uses_92_to_110():
    low, high = widen_range(100.0, peak=False)
    assert low == round(100.0 * NON_PEAK_LOW, 2)
    assert high == round(100.0 * NON_PEAK_HIGH, 2)


def test_widen_range_peak_uses_92_to_140():
    low, high = widen_range(100.0, peak=True)
    assert low == round(100.0 * NON_PEAK_LOW, 2)
    assert high == round(100.0 * PEAK_HIGH, 2)


# ---------- peak hours ----------


@pytest.mark.parametrize(
    "when,expected,why",
    [
        # weekday 0=Mon ... 6=Sun
        (datetime(2026, 5, 4, 8, 0), True, "Mon 8 am morning rush"),     # Mon
        (datetime(2026, 5, 4, 9, 0), False, "Mon 9 am — window is 7-9 exclusive"),
        (datetime(2026, 5, 4, 18, 30), True, "Mon 6:30 pm evening rush"),
        (datetime(2026, 5, 4, 19, 0), False, "Mon 7 pm — exclusive end"),
        (datetime(2026, 5, 8, 22, 0), True, "Fri 10 pm — late-night start"),
        (datetime(2026, 5, 9, 1, 30), True, "Sat 1:30 am — Fri-night carryover"),
        (datetime(2026, 5, 9, 22, 0), True, "Sat 10 pm"),
        (datetime(2026, 5, 10, 1, 30), True, "Sun 1:30 am — Sat-night carryover"),
        (datetime(2026, 5, 10, 3, 0), False, "Sun 3 am — outside window"),
        (datetime(2026, 5, 10, 22, 0), False, "Sun 10 pm — Sun-night not peak"),
        (datetime(2026, 5, 6, 14, 0), False, "Wed 2 pm — midday"),
    ],
)
def test_is_peak_hour(when, expected, why):
    assert is_peak_hour(when) is expected, why


# ---------- store helpers ----------


def test_city_centroid_parses_city_id():
    assert city_centroid("city_37.78_-122.42") == (37.78, -122.42)
    assert city_centroid("city_-22.5_45.0") == (-22.5, 45.0)


def test_city_centroid_rejects_garbage():
    with pytest.raises(ValueError):
        city_centroid("city_no_match")


def test_haversine_zero_for_same_point():
    assert haversine_miles(37.78, -122.42, 37.78, -122.42) == pytest.approx(0.0, abs=1e-6)


def test_haversine_known_distance():
    # SF to LA is ~347 miles great-circle
    miles = haversine_miles(37.7749, -122.4194, 34.0522, -118.2437)
    assert 340 < miles < 360


# ---------- closest_covered_city ----------


def test_closest_covered_city_uses_normalized_data(isolated_data_dir):
    """Drive the store with a tiny rate_cards.json and verify nearest-city wins."""
    import json
    rc = [
        RateCard(
            city_id="city_37.78_-122.42", city_name="San Francisco", state="CA",
            service="uber", tier="uber_x",
            base_fare=2.0, per_mile=1.0, per_minute=0.2, booking_fee=2.0, minimum_fare=7.0,
            sources=["x"], confidence="medium", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
        RateCard(
            city_id="city_40.71_-74.0", city_name="New York", state="NY",
            service="uber", tier="uber_x",
            base_fare=2.5, per_mile=1.7, per_minute=0.3, booking_fee=2.5, minimum_fare=8.0,
            sources=["x"], confidence="medium", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
    ]
    from farecompare import paths
    paths.RATE_CARDS.write_text(json.dumps([c.model_dump(mode="json") for c in rc], default=str))
    reset_cache()

    # An origin in Oakland (close to SF) should resolve to SF
    result = closest_covered_city(37.804, -122.271)
    assert result is not None
    cid, name, miles = result
    assert name == "San Francisco"
    assert miles < 15

    # An origin in Hoboken should resolve to NYC
    result = closest_covered_city(40.7439, -74.0324)
    assert result is not None
    assert result[1] == "New York"


# ---------- estimate_fare end-to-end (mocked geocode + route) ----------


async def test_estimate_fare_returns_one_estimate_per_tier(isolated_data_dir, monkeypatch):
    """Drive the pipeline with mocked Phase 1 calls and a minimal rate-card file."""
    import json

    cards = [
        RateCard(
            city_id="city_37.78_-122.42", city_name="San Francisco", state="California",
            service="uber", tier="uber_x",
            base_fare=2.20, per_mile=1.55, per_minute=0.30, booking_fee=2.45, minimum_fare=7.50,
            sources=["https://getridewise.com/us/california/san-francisco"],
            confidence="medium", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
        RateCard(
            city_id="city_37.78_-122.42", city_name="San Francisco", state="California",
            service="lyft", tier="lyft_standard",
            base_fare=2.00, per_mile=1.50, per_minute=0.28, booking_fee=2.50, minimum_fare=7.25,
            sources=["https://getridewise.com/us/california/san-francisco"],
            confidence="medium", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
    ]
    from farecompare import paths
    paths.RATE_CARDS.write_text(json.dumps([c.model_dump(mode="json") for c in cards], default=str))
    reset_cache()

    # Mock geocode + route so the test stays offline
    import farecompare.fares.estimator as est_mod

    async def fake_geocode(addr):
        if "novato" in addr.lower():
            return Coordinates(lat=38.108, lon=-122.570, display_name="Novato, CA")
        return Coordinates(lat=37.7793, lon=-122.4193, display_name="San Francisco, CA")

    async def fake_route(o, d):
        return RouteResult(distance_meters=43900.0, duration_seconds=2580.0, geometry={})

    monkeypatch.setattr(est_mod, "geocode", fake_geocode)
    monkeypatch.setattr(est_mod, "route", fake_route)

    # Tuesday 2pm — explicitly non-peak so range widening is the 0.92/1.10 form
    when = datetime(2026, 5, 5, 14, 0)
    result = await estimate_fare("Novato, CA", "San Francisco, CA", when=when)

    assert isinstance(result, FareEstimateResult)
    assert result.distance_miles == pytest.approx(27.28, abs=0.5)
    assert result.duration_minutes == pytest.approx(43.0, abs=1)
    assert result.city_name == "San Francisco"

    # One estimate per tier, sorted ascending by point
    assert len(result.estimates) == 2
    assert result.estimates[0].point_estimate <= result.estimates[1].point_estimate
    assert result.cheapest == result.estimates[0]

    # Lyft Standard is cheaper than UberX with these rates
    assert result.cheapest.tier == "lyft_standard"

    # Non-peak range factors
    cheapest = result.cheapest
    assert cheapest.fare_low == pytest.approx(cheapest.point_estimate * NON_PEAK_LOW, abs=0.02)
    assert cheapest.fare_high == pytest.approx(cheapest.point_estimate * NON_PEAK_HIGH, abs=0.02)
    assert cheapest.peak_hour_warning is False

    # Surge disclaimer always present
    assert any("surge" in w.lower() for w in result.warnings)


async def test_estimate_fare_raises_when_no_rate_cards(isolated_data_dir):
    reset_cache()
    with pytest.raises(FareEstimationError):
        await estimate_fare("Anywhere", "Elsewhere")


async def test_estimate_fare_warns_when_destination_far_from_origin_city(
    isolated_data_dir, monkeypatch
):
    import json

    card = RateCard(
        city_id="city_37.78_-122.42", city_name="San Francisco", state="California",
        service="uber", tier="uber_x",
        base_fare=2.20, per_mile=1.55, per_minute=0.30, booking_fee=2.45, minimum_fare=7.50,
        sources=["x"], confidence="medium", stale=False,
        last_updated=datetime.now(timezone.utc),
    )
    from farecompare import paths
    paths.RATE_CARDS.write_text(json.dumps([card.model_dump(mode="json")], default=str))
    reset_cache()

    import farecompare.fares.estimator as est_mod

    async def fake_geocode(addr):
        if "san francisco" in addr.lower():
            return Coordinates(lat=37.78, lon=-122.42, display_name="SF")
        # Destination way outside SF
        return Coordinates(lat=36.0, lon=-115.0, display_name="Las Vegas")

    async def fake_route(o, d):
        return RouteResult(distance_meters=900_000.0, duration_seconds=30_000.0, geometry={})

    monkeypatch.setattr(est_mod, "geocode", fake_geocode)
    monkeypatch.setattr(est_mod, "route", fake_route)

    result = await estimate_fare("San Francisco, CA", "Las Vegas, NV",
                                 when=datetime(2026, 5, 5, 14, 0))
    assert any("destination" in w.lower() for w in result.warnings)


async def test_estimate_fare_raises_when_origin_outside_coverage(
    isolated_data_dir, monkeypatch
):
    import json

    card = RateCard(
        city_id="city_37.78_-122.42", city_name="San Francisco", state="California",
        service="uber", tier="uber_x",
        base_fare=2.20, per_mile=1.55, per_minute=0.30, booking_fee=2.45, minimum_fare=7.50,
        sources=["x"], confidence="medium", stale=False,
        last_updated=datetime.now(timezone.utc),
    )
    from farecompare import paths
    paths.RATE_CARDS.write_text(json.dumps([card.model_dump(mode="json")], default=str))
    reset_cache()

    import farecompare.fares.estimator as est_mod

    async def fake_geocode(addr):
        # Origin in Maine, far from SF
        if "portland" in addr.lower():
            return Coordinates(lat=43.66, lon=-70.26, display_name="Portland, ME")
        return Coordinates(lat=43.7, lon=-70.3, display_name="Falmouth, ME")

    async def fake_route(o, d):
        return RouteResult(distance_meters=10000, duration_seconds=600, geometry={})

    monkeypatch.setattr(est_mod, "geocode", fake_geocode)
    monkeypatch.setattr(est_mod, "route", fake_route)

    with pytest.raises(FareEstimationError, match="nearest covered city"):
        await estimate_fare("Portland, ME", "Falmouth, ME")


def test_card_age_days_handles_naive_datetime():
    """Dates loaded from JSON come back tz-naive; the helper must still work."""
    naive_old = datetime.now() - timedelta(days=200)
    card = RateCard(
        city_id="city_0.0_0.0", city_name="X", service="uber", tier="uber_x",
        base_fare=1.0, per_mile=1.0, per_minute=0.1, booking_fee=0.0, minimum_fare=1.0,
        sources=["x"], confidence="medium", stale=True, last_updated=naive_old,
    )
    age = card_age_days(card)
    assert 199 <= age <= 201
