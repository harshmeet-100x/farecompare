"""Driving distance/duration via OSRM's public demo server.

OSRM endpoint expects coordinates in `lon,lat` order (NOT lat,lon) — the most
common bug when wiring this up. Cache key rounds to 4dp (~10 m precision)
so near-identical origins/destinations share a cache entry."""

from __future__ import annotations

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
from farecompare.routing.models import Coordinates, RouteResult, RoutingError, _ServerError

logger = get_logger(__name__)

_OSRM_BASE = "https://router.project-osrm.org/route/v1/driving"
_COORD_PRECISION = 4  # ~10 m at the equator
_cache: JsonCache | None = None


def _get_cache() -> JsonCache:
    global _cache
    if _cache is None or _cache.path != paths.ROUTES_CACHE:
        _cache = JsonCache(paths.ROUTES_CACHE)
    return _cache


def _cache_key(origin: Coordinates, destination: Coordinates) -> str:
    return (
        f"{round(origin.lat, _COORD_PRECISION)},{round(origin.lon, _COORD_PRECISION)}"
        f"|{round(destination.lat, _COORD_PRECISION)},{round(destination.lon, _COORD_PRECISION)}"
    )


@retry(
    retry=retry_if_exception_type((httpx.NetworkError, httpx.TimeoutException, _ServerError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
async def _fetch_osrm(origin: Coordinates, destination: Coordinates) -> dict:
    url = (
        f"{_OSRM_BASE}/"
        f"{origin.lon},{origin.lat};{destination.lon},{destination.lat}"
        "?overview=full&geometries=geojson"
    )
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url)
    if resp.status_code >= 500:
        raise _ServerError(f"OSRM returned {resp.status_code}")
    if resp.status_code >= 400:
        raise RoutingError(f"OSRM {resp.status_code}: {resp.text[:200]}")
    return resp.json()


async def route(origin: Coordinates, destination: Coordinates) -> RouteResult:
    """Driving route between two coordinate pairs.

    Caches by rounded coords so a city-block jitter still hits the cache."""
    cache = _get_cache()
    key = _cache_key(origin, destination)

    cached = await cache.get(key)
    if cached:
        return RouteResult(**cached)

    logger.info(
        "routing %.4f,%.4f → %.4f,%.4f",
        origin.lat,
        origin.lon,
        destination.lat,
        destination.lon,
    )
    data = await _fetch_osrm(origin, destination)
    routes = data.get("routes")
    if not routes:
        raise RoutingError(f"OSRM returned no routes (code={data.get('code')})")

    top = routes[0]
    result = RouteResult(
        distance_meters=float(top["distance"]),
        duration_seconds=float(top["duration"]),
        geometry=top["geometry"],
    )
    await cache.set(key, result.model_dump())
    return result
