"""Address → coordinates via Nominatim's public API.

Nominatim usage policy (https://operations.osmfoundation.org/policies/nominatim/):
- Real User-Agent identifying the application and a contact
- Maximum 1 request per second
- Cache results client-side
We honor all three."""

from __future__ import annotations

import asyncio
import time

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from farecompare import paths
from farecompare.log import get_logger
from farecompare.routing.cache import JsonCache
from farecompare.routing.models import Coordinates, GeocodeError, _ServerError

logger = get_logger(__name__)

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
_USER_AGENT = "farecompare-poc/0.1 (contact: harshmeet@100x.inc)"
_FROM_HEADER = "harshmeet@100x.inc"
_MIN_INTERVAL_SECONDS = 1.05  # Nominatim policy: max 1 req/sec — small buffer

_rate_lock = asyncio.Lock()
_last_request_at: float = 0.0
_cache: JsonCache | None = None


def _get_cache() -> JsonCache:
    global _cache
    if _cache is None or _cache.path != paths.GEOCODE_CACHE:
        _cache = JsonCache(paths.GEOCODE_CACHE)
    return _cache


async def _throttle() -> None:
    """Sleep just long enough that we hit Nominatim no faster than 1 req/sec."""
    global _last_request_at
    async with _rate_lock:
        now = time.monotonic()
        delta = now - _last_request_at
        if delta < _MIN_INTERVAL_SECONDS:
            await asyncio.sleep(_MIN_INTERVAL_SECONDS - delta)
        _last_request_at = time.monotonic()


@retry(
    retry=retry_if_exception_type((httpx.NetworkError, httpx.TimeoutException, _ServerError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
async def _fetch_nominatim(address: str) -> list[dict]:
    headers = {
        "User-Agent": _USER_AGENT,
        "From": _FROM_HEADER,
        "Accept": "application/json",
    }
    params = {"q": address, "format": "json", "limit": 1, "addressdetails": 1}
    await _throttle()
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(_NOMINATIM_URL, params=params, headers=headers)
    if resp.status_code >= 500:
        raise _ServerError(f"Nominatim returned {resp.status_code}")
    if resp.status_code >= 400:
        raise GeocodeError(f"Nominatim {resp.status_code} for {address!r}: {resp.text[:200]}")
    return resp.json()


async def geocode(address: str) -> Coordinates:
    """Resolve a free-form address to coordinates.

    Cache hit returns immediately; misses pay the 1-sec rate-limit cost."""
    if not address or not address.strip():
        raise GeocodeError("empty address")

    key = address.strip().lower()
    cache = _get_cache()

    cached = await cache.get(key)
    if cached:
        return Coordinates(**cached)

    logger.info("geocoding [bold]%s[/bold]", address)
    results = await _fetch_nominatim(address)
    if not results:
        raise GeocodeError(f"no results for {address!r}")

    top = results[0]
    coords = Coordinates(
        lat=float(top["lat"]),
        lon=float(top["lon"]),
        display_name=top.get("display_name", address),
    )
    await cache.set(key, coords.model_dump())
    return coords


@retry(
    retry=retry_if_exception_type((httpx.NetworkError, httpx.TimeoutException, _ServerError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
async def _fetch_nominatim_search(query: str, limit: int) -> list[dict]:
    headers = {
        "User-Agent": _USER_AGENT,
        "From": _FROM_HEADER,
        "Accept": "application/json",
    }
    params = {
        "q": query,
        "format": "json",
        "limit": limit,
        "addressdetails": 1,
        "countrycodes": "us",  # PoC scope is US-only
    }
    await _throttle()
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(_NOMINATIM_URL, params=params, headers=headers)
    if resp.status_code >= 500:
        raise _ServerError(f"Nominatim returned {resp.status_code}")
    if resp.status_code >= 400:
        return []
    return resp.json()


async def search(query: str, limit: int = 5) -> list[Coordinates]:
    """Autocomplete-friendly search: return up to `limit` US-only results.

    Uncached on purpose — autocomplete queries are partial strings that mostly
    don't repeat, and caching them would balloon the geocode cache file."""
    if not query or len(query.strip()) < 3:
        return []
    raw = await _fetch_nominatim_search(query.strip(), limit)
    out: list[Coordinates] = []
    for r in raw:
        try:
            out.append(
                Coordinates(
                    lat=float(r["lat"]),
                    lon=float(r["lon"]),
                    display_name=r.get("display_name", query),
                )
            )
        except (KeyError, ValueError):
            continue
    return out


@retry(
    retry=retry_if_exception_type((httpx.NetworkError, httpx.TimeoutException, _ServerError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
async def reverse(lat: float, lon: float) -> Coordinates:
    """Coords → address. Used when the user pins a location on the map."""
    headers = {
        "User-Agent": _USER_AGENT,
        "From": _FROM_HEADER,
        "Accept": "application/json",
    }
    params = {"lat": lat, "lon": lon, "format": "json", "zoom": 18, "addressdetails": 1}
    await _throttle()
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            "https://nominatim.openstreetmap.org/reverse", params=params, headers=headers
        )
    if resp.status_code >= 500:
        raise _ServerError(f"Nominatim returned {resp.status_code}")
    if resp.status_code >= 400:
        raise GeocodeError(f"Nominatim {resp.status_code} on reverse for ({lat}, {lon})")
    data = resp.json()
    if "lat" not in data:
        raise GeocodeError(f"no reverse-geocode result for ({lat}, {lon})")
    return Coordinates(
        lat=float(data["lat"]),
        lon=float(data["lon"]),
        display_name=data.get("display_name", f"{lat:.4f}, {lon:.4f}"),
    )
