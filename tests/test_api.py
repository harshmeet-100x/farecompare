"""Phase 6 API tests via FastAPI's TestClient.

estimate_fare is mocked so we don't hit Nominatim/OSRM. Cities and healthz
read the actual rate cards file (seeded into a tmp dir per test)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from farecompare.data.models import RateCard
from farecompare.fares.models import FareEstimate, FareEstimateResult
from farecompare.routing import Coordinates


def _seed_cards(tmp_path) -> None:
    cards = [
        RateCard(
            city_id="city_37.78_-122.42", city_name="San Francisco", state="California",
            service="uber", tier="uber_x",
            base_fare=2.20, per_mile=1.55, per_minute=0.30, booking_fee=2.45, minimum_fare=7.50,
            sources=["x"], confidence="medium", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
        RateCard(
            city_id="city_37.78_-122.42", city_name="San Francisco", state="California",
            service="lyft", tier="lyft_standard",
            base_fare=2.00, per_mile=1.50, per_minute=0.28, booking_fee=2.50, minimum_fare=7.25,
            sources=["x"], confidence="high", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
        RateCard(
            city_id="city_40.71_-74.0", city_name="New York", state="New York",
            service="uber", tier="uber_x",
            base_fare=2.55, per_mile=1.75, per_minute=0.35, booking_fee=2.55, minimum_fare=8.0,
            sources=["x"], confidence="low", stale=False,
            last_updated=datetime.now(timezone.utc),
        ),
    ]
    from farecompare import paths
    paths.RATE_CARDS.write_text(
        json.dumps([c.model_dump(mode="json") for c in cards], default=str)
    )


@pytest.fixture
def client(isolated_data_dir):
    """Build the FastAPI TestClient with rate cards seeded into the isolated tmp dir."""
    _seed_cards(isolated_data_dir)
    from farecompare.fares.store import reset_cache
    reset_cache()
    # Import lazily so the module picks up the patched paths
    from farecompare.api.main import app
    with TestClient(app) as c:
        yield c


def test_root_returns_endpoint_listing(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "FareCompare PoC"
    assert any("/estimate" in ep for ep in body["endpoints"])


def test_cities_lists_seeded_cities(client):
    resp = client.get("/cities")
    assert resp.status_code == 200
    body = resp.json()
    names = {c["city_name"] for c in body}
    assert names == {"San Francisco", "New York"}
    sf = next(c for c in body if c["city_name"] == "San Francisco")
    assert sf["tier_count"] == 2  # one Uber + one Lyft tier in the fixture


def test_healthz_reports_card_counts_and_freshness(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["rate_cards_loaded"] == 3
    assert body["cities_covered"] == 2
    assert body["stale_count"] == 0
    # Every registered scraper is in the status map
    assert "ridewise" in body["scrapers_status"]
    assert "ridesharingdriver" in body["scrapers_status"]


def test_estimate_post_returns_fare_result(client, monkeypatch):
    fake_result = FareEstimateResult(
        origin_address="Novato, CA",
        destination_address="San Francisco, CA",
        origin_coords=Coordinates(lat=38.108, lon=-122.570, display_name="Novato"),
        destination_coords=Coordinates(lat=37.7793, lon=-122.4193, display_name="SF"),
        city_name="San Francisco",
        distance_miles=27.3,
        duration_minutes=43.0,
        estimates=[
            FareEstimate(
                service="lyft", tier="lyft_standard", tier_display_name="Lyft Standard",
                fare_low=54.5, fare_high=65.2, point_estimate=59.3,
                confidence="medium", peak_hour_warning=False, rate_card_age_days=2,
            ),
            FareEstimate(
                service="uber", tier="uber_x", tier_display_name="Uber X",
                fare_low=56.8, fare_high=67.9, point_estimate=61.7,
                confidence="medium", peak_hour_warning=False, rate_card_age_days=2,
            ),
        ],
        cheapest=FareEstimate(
            service="lyft", tier="lyft_standard", tier_display_name="Lyft Standard",
            fare_low=54.5, fare_high=65.2, point_estimate=59.3,
            confidence="medium", peak_hour_warning=False, rate_card_age_days=2,
        ),
        warnings=["surge not modeled in v1"],
    )

    async def fake(origin, destination, **kw):
        return fake_result

    import farecompare.api.main as api_main
    monkeypatch.setattr(api_main, "estimate_fare", fake)

    resp = client.post("/estimate", json={"from": "Novato, CA", "to": "San Francisco, CA"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["distance_miles"] == 27.3
    assert body["city_name"] == "San Francisco"
    assert len(body["estimates"]) == 2
    assert body["cheapest"]["tier"] == "lyft_standard"


def test_estimate_post_handles_uncovered_origin(client, monkeypatch):
    from farecompare.fares import FareEstimationError
    import farecompare.api.main as api_main

    async def fail(origin, destination, **kw):
        raise FareEstimationError("origin is ~500 mi from any covered city")

    monkeypatch.setattr(api_main, "estimate_fare", fail)
    resp = client.post("/estimate", json={"from": "Antarctica", "to": "Mars"})
    assert resp.status_code == 422
    assert "covered" in resp.json()["detail"].lower()


def test_estimate_post_handles_geocode_error(client, monkeypatch):
    from farecompare.routing import GeocodeError
    import farecompare.api.main as api_main

    async def fail(origin, destination, **kw):
        raise GeocodeError("no results for 'qwertyuiop'")

    monkeypatch.setattr(api_main, "estimate_fare", fail)
    resp = client.post("/estimate", json={"from": "qwertyuiop", "to": "asdf"})
    assert resp.status_code == 400


def test_estimate_post_rejects_missing_fields(client):
    resp = client.post("/estimate", json={"from": "Novato"})  # no "to"
    assert resp.status_code == 422  # pydantic validation


def test_search_returns_results(client, monkeypatch):
    from farecompare.routing import Coordinates
    import farecompare.api.main as api_main

    async def fake_search(q, limit=5):
        return [Coordinates(lat=37.78, lon=-122.42, display_name=f"{q} match")]

    monkeypatch.setattr(api_main, "search", fake_search)
    resp = client.get("/search", params={"q": "Novato"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["display_name"] == "Novato match"


def test_search_short_query_returns_empty(client):
    resp = client.get("/search", params={"q": "ab"})
    assert resp.status_code == 200
    assert resp.json() == []


def test_reverse_returns_address(client, monkeypatch):
    from farecompare.routing import Coordinates
    import farecompare.api.main as api_main

    async def fake_reverse(lat, lon):
        return Coordinates(lat=lat, lon=lon, display_name="Pinned location")

    monkeypatch.setattr(api_main, "reverse", fake_reverse)
    resp = client.get("/reverse", params={"lat": 37.78, "lon": -122.42})
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Pinned location"


def test_reverse_rejects_out_of_range(client):
    resp = client.get("/reverse", params={"lat": 200, "lon": 0})
    assert resp.status_code == 400


def test_estimate_when_passed_through_to_estimator(client, monkeypatch):
    """The 'when' field on /estimate must reach estimate_fare() so peak-hour
    detection runs against the user-chosen time, not the server's clock."""
    captured = {}

    async def fake(origin, destination, when=None):
        captured["when"] = when
        from farecompare.fares.models import FareEstimate, FareEstimateResult
        from farecompare.routing import Coordinates
        cheap = FareEstimate(
            service="lyft", tier="lyft_standard", tier_display_name="Lyft Standard",
            fare_low=10.0, fare_high=15.0, point_estimate=12.0,
            confidence="medium", peak_hour_warning=False, rate_card_age_days=0,
        )
        return FareEstimateResult(
            origin_address="A", destination_address="B",
            origin_coords=Coordinates(lat=37.78, lon=-122.42, display_name="A"),
            destination_coords=Coordinates(lat=37.79, lon=-122.43, display_name="B"),
            city_name="X", distance_miles=1.0, duration_minutes=5.0,
            estimates=[cheap], cheapest=cheap, warnings=[],
        )

    import farecompare.api.main as api_main
    monkeypatch.setattr(api_main, "estimate_fare", fake)

    resp = client.post(
        "/estimate",
        json={"from": "A", "to": "B", "when": "2026-05-08T18:30:00+00:00"},
    )
    assert resp.status_code == 200
    assert captured["when"] is not None
    assert captured["when"].hour == 18  # forwarded intact
