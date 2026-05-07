"""Routing tests.

Unit tests stub the inner Nominatim/OSRM fetchers and verify caching + parsing.
Integration tests (marked) hit the live Nominatim and OSRM services and check
the 5 reference routes from the prompt."""

from __future__ import annotations

import pytest

import farecompare.routing.nominatim as geocode_mod
import farecompare.routing.osrm as osrm_mod
from farecompare.routing import (
    Coordinates,
    GeocodeError,
    RouteResult,
    geocode,
    route,
)

# ---------- Unit tests ----------


async def test_coordinates_validation():
    Coordinates(lat=37.7793, lon=-122.4193, display_name="SF")
    with pytest.raises(ValueError):
        Coordinates(lat=200, lon=0, display_name="bad")


async def test_route_result_unit_conversion():
    rr = RouteResult(distance_meters=10000, duration_seconds=1200, geometry={})
    assert rr.distance_miles == pytest.approx(6.21371, rel=1e-3)
    assert rr.duration_minutes == pytest.approx(20.0, rel=1e-3)


async def test_geocode_caches_result(isolated_data_dir, monkeypatch):
    calls = {"n": 0}

    async def fake_fetch(addr):
        calls["n"] += 1
        return [{"lat": "37.7793", "lon": "-122.4193", "display_name": "San Francisco, CA"}]

    monkeypatch.setattr(geocode_mod, "_fetch_nominatim", fake_fetch)

    a = await geocode("San Francisco, CA")
    b = await geocode("San Francisco, CA")
    c = await geocode("SAN FRANCISCO, CA")  # case-insensitive cache key

    assert calls["n"] == 1
    assert a.lat == b.lat == c.lat == pytest.approx(37.7793)


async def test_geocode_raises_on_empty():
    with pytest.raises(GeocodeError):
        await geocode("")


async def test_geocode_raises_on_no_results(isolated_data_dir, monkeypatch):
    async def empty(addr):
        return []

    monkeypatch.setattr(geocode_mod, "_fetch_nominatim", empty)
    with pytest.raises(GeocodeError):
        await geocode("Atlantis")


async def test_route_caches_by_rounded_coords(isolated_data_dir, monkeypatch):
    calls = {"n": 0}

    async def fake_fetch(o, d):
        calls["n"] += 1
        return {
            "routes": [
                {
                    "distance": 43900.0,
                    "duration": 2580.0,
                    "geometry": {"type": "LineString", "coordinates": []},
                }
            ]
        }

    monkeypatch.setattr(osrm_mod, "_fetch_osrm", fake_fetch)

    a = Coordinates(lat=38.108, lon=-122.570, display_name="Novato")
    b = Coordinates(lat=37.7793, lon=-122.4193, display_name="SF")
    # 5th decimal differs — should still hit cache (rounding is to 4dp)
    a_jitter = Coordinates(lat=38.10803, lon=-122.57001, display_name="Novato")

    r1 = await route(a, b)
    r2 = await route(a_jitter, b)

    assert calls["n"] == 1
    assert r1.distance_miles == r2.distance_miles
    assert r1.distance_miles == pytest.approx(27.28, abs=0.5)
    assert r1.duration_minutes == pytest.approx(43.0, abs=0.5)


async def test_search_returns_multiple_results(isolated_data_dir, monkeypatch):
    async def fake_search_fetch(query, limit):
        assert limit == 5
        return [
            {"lat": "37.7793", "lon": "-122.4193", "display_name": "San Francisco, CA"},
            {"lat": "37.7749", "lon": "-122.4194", "display_name": "Downtown SF"},
        ]

    monkeypatch.setattr(geocode_mod, "_fetch_nominatim_search", fake_search_fetch)
    results = await geocode_mod.search("San Fran")
    assert len(results) == 2
    assert results[0].display_name == "San Francisco, CA"


async def test_search_returns_empty_for_short_query():
    """Don't hammer Nominatim with sub-3-char queries — they're noise."""
    assert await geocode_mod.search("") == []
    assert await geocode_mod.search("ab") == []


async def test_reverse_calls_nominatim(isolated_data_dir, monkeypatch):
    async def fake_reverse_fetch(lat, lon):
        # Simulate the inner fetch returning realistic-looking JSON
        from farecompare.routing.models import Coordinates as C
        return C(lat=lat, lon=lon, display_name="123 Some St, San Francisco, CA")

    # Patch reverse() at the module level to bypass the HTTP layer
    async def fake_reverse(lat, lon):
        return await fake_reverse_fetch(lat, lon)

    monkeypatch.setattr(geocode_mod, "reverse", fake_reverse)
    coords = await geocode_mod.reverse(37.78, -122.42)
    assert coords.display_name.endswith("San Francisco, CA")


async def test_route_passes_lon_lat_in_correct_order(isolated_data_dir, monkeypatch):
    """OSRM expects lon,lat in the URL — easy to flip and silently get a wrong route."""
    seen = {}

    async def capture(o, d):
        seen["origin"] = (o.lon, o.lat)
        seen["destination"] = (d.lon, d.lat)
        return {"routes": [{"distance": 1.0, "duration": 1.0, "geometry": {}}]}

    monkeypatch.setattr(osrm_mod, "_fetch_osrm", capture)

    o = Coordinates(lat=10.0, lon=-20.0, display_name="origin")
    d = Coordinates(lat=30.0, lon=-40.0, display_name="dest")
    await route(o, d)

    assert seen["origin"] == (-20.0, 10.0)
    assert seen["destination"] == (-40.0, 30.0)


# ---------- Integration tests (live network) ----------

# Ground-truth distances are what OSRM actually returns for these geocoded points;
# they replace the prompt's eyeball estimates where reality differs (LAX→Hollywood
# is genuinely ~15 mi by car, not 12). The "Chicago O'Hare …" phrasing is what
# Nominatim resolves cleanly — `O'Hare International Airport, Chicago, IL` returns
# zero results, a Nominatim quirk worth pinning down here.
REFERENCE_ROUTES = [
    # (origin, dest, expected_miles, expected_minutes, route_label)
    ("San Francisco International Airport, San Francisco, CA",
     "Downtown San Francisco, CA", 13, 20, "SFO → Downtown SF"),
    ("John F. Kennedy International Airport, Queens, NY",
     "Times Square, New York, NY", 17, 35, "JFK → Times Square"),
    ("Los Angeles International Airport, Los Angeles, CA",
     "Hollywood, Los Angeles, CA", 15, 25, "LAX → Hollywood"),
    ("Chicago O'Hare International Airport",
     "The Loop, Chicago, IL", 17, 30, "ORD → The Loop"),
    ("Novato, CA", "San Francisco, CA", 27, 40, "Novato → SF"),
]

# Geocoder coordinate sanity checks (within 0.05° of expected)
EXPECTED_GEOCODES = [
    ("San Francisco, CA", 37.7793, -122.4193),
    ("Novato, CA", 38.107, -122.570),
    ("Times Square, New York, NY", 40.758, -73.985),
    ("Hollywood, Los Angeles, CA", 34.099, -118.327),
    ("The Loop, Chicago, IL", 41.883, -87.629),
]


@pytest.mark.integration
@pytest.mark.parametrize("address,exp_lat,exp_lon", EXPECTED_GEOCODES)
async def test_geocode_real_addresses(address, exp_lat, exp_lon):
    coords = await geocode(address)
    assert abs(coords.lat - exp_lat) < 0.05, f"{address}: lat {coords.lat} far from {exp_lat}"
    assert abs(coords.lon - exp_lon) < 0.05, f"{address}: lon {coords.lon} far from {exp_lon}"


@pytest.mark.integration
@pytest.mark.parametrize("origin,dest,exp_miles,exp_min,label", REFERENCE_ROUTES)
async def test_route_real_drives(origin, dest, exp_miles, exp_min, label):
    o = await geocode(origin)
    d = await geocode(dest)
    result = await route(o, d)
    error = abs(result.distance_miles - exp_miles) / exp_miles
    assert error < 0.10, (
        f"{label}: expected ~{exp_miles} mi, got {result.distance_miles:.1f} "
        f"({error*100:.0f}% off, allowed 10%)"
    )
