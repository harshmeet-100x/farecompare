"""Fare estimation engine.

estimate_fare(origin, destination) → FareEstimateResult containing one
FareEstimate per available tier in the closest covered city. Uses the
canonical fare formula and applies a low/high range based on uncertainty
plus a peak-hour widener."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List, Optional

from farecompare.data.models import RateCard
from farecompare.data.tiers import display_name
from farecompare.fares.models import FareEstimate, FareEstimateResult
from farecompare.fares.peak import is_peak_hour
from farecompare.fares.store import (
    cards_for_city,
    city_centroid,
    closest_covered_city,
    haversine_miles,
    load_rate_cards,
)
from farecompare.log import get_logger
from farecompare.routing import GeocodeError, geocode, route

logger = get_logger(__name__)

# How far origin can be from the closest covered city before we consider it
# uncovered. Picked to be permissive — the demo cities are major US metros
# and 75 miles still includes most surrounding suburbs.
COVERAGE_MILES = 75.0

# How far the destination can drift from the origin's city before we warn
# the user that the rate card may not apply (e.g. origin in SF, destination
# in San Jose — different rate zones in reality).
CITY_BOUNDARY_MILES = 30.0

# Range widening
NON_PEAK_LOW = 0.92
NON_PEAK_HIGH = 1.10
PEAK_HIGH = 1.40


class FareEstimationError(RuntimeError):
    """No estimate could be produced (e.g., area is uncovered)."""


def _safe_round(x: float) -> float:
    return round(x, 2)


def compute_fare(card: RateCard, miles: float, minutes: float) -> float:
    raw = (
        card.base_fare
        + card.per_mile * miles
        + card.per_minute * minutes
        + card.booking_fee
    )
    return max(raw, card.minimum_fare)


def widen_range(point_estimate: float, peak: bool) -> tuple[float, float]:
    high_factor = PEAK_HIGH if peak else NON_PEAK_HIGH
    return _safe_round(point_estimate * NON_PEAK_LOW), _safe_round(point_estimate * high_factor)


def card_age_days(card: RateCard, now: Optional[datetime] = None) -> int:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    last = card.last_updated
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return max(0, (now - last).days)


def _build_estimate(
    card: RateCard,
    miles: float,
    minutes: float,
    *,
    peak: bool,
    now: Optional[datetime],
) -> FareEstimate:
    point = compute_fare(card, miles, minutes)
    low, high = widen_range(point, peak)
    return FareEstimate(
        service=card.service,
        tier=card.tier,
        tier_display_name=display_name(card.tier),
        fare_low=low,
        fare_high=high,
        point_estimate=_safe_round(point),
        confidence=card.confidence,
        surge_multiplier=1.0,
        peak_hour_warning=peak,
        rate_card_age_days=card_age_days(card, now=now),
    )


async def estimate_fare(
    origin: str,
    destination: str,
    *,
    city_id: Optional[str] = None,
    when: Optional[datetime] = None,
) -> FareEstimateResult:
    """Estimate fares for every covered tier in the closest covered city.

    Raises:
        GeocodeError: if origin or destination can't be resolved
        FareEstimationError: if no rate cards exist anywhere or the origin is
                             outside our coverage radius
    """
    cards = load_rate_cards()
    if not cards:
        raise FareEstimationError(
            "no normalized rate cards loaded — run `make scrape && make normalize`"
        )

    o_coords = await geocode(origin)
    d_coords = await geocode(destination)
    routing_result = await route(o_coords, d_coords)

    miles = routing_result.distance_miles
    minutes = routing_result.duration_minutes

    # Pick the city. Caller-supplied city_id wins, otherwise nearest-by-haversine.
    warnings: List[str] = []
    if city_id is None:
        nearest = closest_covered_city(o_coords.lat, o_coords.lon)
        if nearest is None:
            raise FareEstimationError("no rate cards available")
        city_id, city_name, miles_to_city = nearest
        if miles_to_city > COVERAGE_MILES:
            raise FareEstimationError(
                f"origin is ~{miles_to_city:.0f} mi from the nearest covered city "
                f"({city_name}); try a major US city like San Francisco, New York, "
                "or Los Angeles."
            )
    else:
        city_cards_check = cards_for_city(city_id)
        if not city_cards_check:
            raise FareEstimationError(f"no rate cards for city_id={city_id!r}")
        city_name = city_cards_check[0].city_name

    # Cross-city warning — destination far from the chosen city's centroid.
    centroid_lat, centroid_lon = city_centroid(city_id)
    miles_dest_to_city = haversine_miles(
        d_coords.lat, d_coords.lon, centroid_lat, centroid_lon
    )
    if miles_dest_to_city > CITY_BOUNDARY_MILES:
        warnings.append(
            f"destination is ~{miles_dest_to_city:.0f} mi from {city_name}; "
            "rate card is for the origin's city and may not match the destination's region"
        )

    # Build per-tier estimates
    peak = is_peak_hour(when)
    if peak:
        warnings.append("peak demand window — high-end estimate widened to +40%")

    estimates: List[FareEstimate] = []
    seen_stale = False
    for card in cards_for_city(city_id):
        est = _build_estimate(card, miles, minutes, peak=peak, now=when)
        estimates.append(est)
        if card.stale:
            seen_stale = True

    if seen_stale:
        warnings.append("some rate cards are >180 days old — accuracy degraded")

    if not estimates:
        raise FareEstimationError(f"no rate-card tiers for {city_name}")

    estimates.sort(key=lambda e: (e.point_estimate, e.tier))
    cheapest = estimates[0]

    # Always-on disclaimer about surge
    warnings.append(
        "surge not modeled in v1 — actual prices may be 1.2–2.5x during peak demand"
    )

    return FareEstimateResult(
        origin_address=o_coords.display_name or origin,
        destination_address=d_coords.display_name or destination,
        origin_coords=o_coords,
        destination_coords=d_coords,
        city_name=city_name,
        distance_miles=_safe_round(miles),
        duration_minutes=_safe_round(minutes),
        estimates=estimates,
        cheapest=cheapest,
        fastest_pickup=None,  # reserved for v2
        warnings=warnings,
    )
