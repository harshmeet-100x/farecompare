"""City unification: each unique raw city_text is geocoded once, then its
coordinates are quantized to a 2-decimal-place grid (~1km bins). Two cities
that geocode to the same grid bin share a city_id and merge."""

from __future__ import annotations

from collections import Counter
from typing import Iterable

from pydantic import BaseModel

from farecompare.log import get_logger
from farecompare.routing import GeocodeError, geocode

logger = get_logger(__name__)

# "National (US)" RidesharingDriver entries don't represent a real geocodable
# place — we exclude them from per-city reconciliation rather than mapping
# them to a synthetic centroid that would skew distance calculations.
NATIONAL_MARKERS: frozenset[str] = frozenset({"national (us)", "national", "united states"})


def is_national(city_text: str) -> bool:
    return city_text.strip().lower() in NATIONAL_MARKERS


class CityResolution(BaseModel):
    city_id: str
    city_name: str
    state: str | None = None
    lat: float
    lon: float


def make_city_id(lat: float, lon: float) -> str:
    """Deterministic ID from rounded coords — 2dp gives ~1.1 km bins at the equator."""
    return f"city_{round(lat, 2)}_{round(lon, 2)}"


def _state_from_display_name(display_name: str) -> str | None:
    """Pull a likely state name out of a Nominatim display string.

    Nominatim returns comma-separated parts ending with country. The state
    (or equivalent first-level admin) is typically near the end."""
    parts = [p.strip() for p in display_name.split(",")]
    # Drop trailing ZIP and country
    candidates = [p for p in parts if p and not p.replace(" ", "").isdigit()]
    if len(candidates) >= 3:
        return candidates[-2]
    return None


async def resolve_cities(
    raw_city_texts: Iterable[str],
) -> tuple[dict[str, CityResolution], list[str]]:
    """Geocode each unique city_text, group by city_id, and pick a display name.

    Returns:
      - mapping from raw city_text → CityResolution (one entry per input text,
        but multiple inputs can share the same city_id)
      - list of city_texts that failed to geocode (skipped downstream)"""
    text_to_resolution: dict[str, CityResolution] = {}
    by_id_names: dict[str, Counter[str]] = {}
    by_id_states: dict[str, Counter[str]] = {}
    by_id_coords: dict[str, tuple[float, float]] = {}
    failed: list[str] = []

    unique_texts = sorted({t.strip() for t in raw_city_texts if t and t.strip()})

    for text in unique_texts:
        if is_national(text):
            continue
        try:
            coords = await geocode(text)
        except GeocodeError as exc:
            logger.warning("city geocode failed for %r: %s", text, exc)
            failed.append(text)
            continue

        cid = make_city_id(coords.lat, coords.lon)
        # Display name: take everything before the first comma — that's the city.
        display = coords.display_name.split(",")[0].strip() or text
        state = _state_from_display_name(coords.display_name)

        by_id_names.setdefault(cid, Counter())[display] += 1
        if state:
            by_id_states.setdefault(cid, Counter())[state] += 1
        by_id_coords.setdefault(cid, (coords.lat, coords.lon))

        text_to_resolution[text] = CityResolution(
            city_id=cid,
            city_name=display,
            state=state,
            lat=coords.lat,
            lon=coords.lon,
        )

    # Rewrite each entry with the most-common display name and state for its city_id.
    for text, res in text_to_resolution.items():
        common_name = by_id_names[res.city_id].most_common(1)[0][0]
        common_state = (
            by_id_states[res.city_id].most_common(1)[0][0]
            if res.city_id in by_id_states
            else None
        )
        text_to_resolution[text] = res.model_copy(
            update={"city_name": common_name, "state": common_state}
        )

    return text_to_resolution, failed
