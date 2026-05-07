"""Loader for the normalized rate cards + closest-city lookup.

Loads `data/normalized/rate_cards.json` once on demand, caches in memory.
Exposes city-by-id and closest-city queries used by the estimator."""

from __future__ import annotations

import json
import math
import re
from typing import Optional

from farecompare import paths
from farecompare.data.models import RateCard
from farecompare.log import get_logger

logger = get_logger(__name__)

_CITY_ID_RE = re.compile(r"^city_(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?)$")
_cached: list[RateCard] | None = None


def reset_cache() -> None:
    """Test helper — drop the in-memory rate-card cache."""
    global _cached
    _cached = None


def load_rate_cards() -> list[RateCard]:
    """Read and validate rate_cards.json. Cached after first call."""
    global _cached
    if _cached is None:
        if not paths.RATE_CARDS.exists():
            logger.warning("no normalized rate cards at %s — run `make normalize` first", paths.RATE_CARDS)
            _cached = []
        else:
            payload = json.loads(paths.RATE_CARDS.read_text(encoding="utf-8"))
            _cached = [RateCard(**row) for row in payload]
    return _cached


def city_centroid(city_id: str) -> tuple[float, float]:
    """Recover (lat, lon) from the deterministic city_id."""
    m = _CITY_ID_RE.match(city_id)
    if not m:
        raise ValueError(f"malformed city_id: {city_id!r}")
    return float(m.group(1)), float(m.group(2))


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles."""
    r_miles = 3958.7613
    rlat1, rlat2 = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlon / 2) ** 2
    return 2 * r_miles * math.asin(math.sqrt(a))


def cards_for_city(city_id: str) -> list[RateCard]:
    return [c for c in load_rate_cards() if c.city_id == city_id]


def closest_covered_city(
    origin_lat: float,
    origin_lon: float,
) -> Optional[tuple[str, str, float]]:
    """Return (city_id, city_name, miles) of the nearest city with rate cards.

    None when no rate cards are loaded at all."""
    cards = load_rate_cards()
    if not cards:
        return None

    seen: dict[str, tuple[str, float]] = {}
    for card in cards:
        if card.city_id in seen:
            continue
        try:
            lat, lon = city_centroid(card.city_id)
        except ValueError:
            continue
        miles = haversine_miles(origin_lat, origin_lon, lat, lon)
        seen[card.city_id] = (card.city_name, miles)

    if not seen:
        return None
    best_id, (best_name, best_miles) = min(seen.items(), key=lambda kv: kv[1][1])
    return best_id, best_name, best_miles
