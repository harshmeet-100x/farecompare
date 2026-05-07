"""Phase 5 CLI tests — drive Typer commands via CliRunner.

The fare-quote test mocks estimate_fare so it doesn't hit Nominatim/OSRM."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from typer.testing import CliRunner

from farecompare.cli import app
from farecompare.data.models import RateCard
from farecompare.fares.models import FareEstimate, FareEstimateResult
from farecompare.routing import Coordinates


def _seed_rate_cards(tmp_path) -> None:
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


def test_cli_help_shows_all_commands():
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in ("quote", "cities", "doctor", "scrape", "version"):
        assert cmd in result.stdout


def test_cli_version():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.stdout


def test_cli_cities_lists_seeded_cities(isolated_data_dir):
    _seed_rate_cards(isolated_data_dir)
    from farecompare.fares.store import reset_cache
    reset_cache()
    result = CliRunner().invoke(app, ["cities"])
    assert result.exit_code == 0
    assert "San Francisco" in result.stdout
    assert "New York" in result.stdout
    assert "2 cities" in result.stdout  # 2 unique city_ids


def test_cli_cities_rejects_unknown_sort(isolated_data_dir):
    _seed_rate_cards(isolated_data_dir)
    result = CliRunner().invoke(app, ["cities", "--sort", "garbage"])
    assert result.exit_code == 2
    assert "Unknown sort" in result.stdout


def test_cli_cities_errors_when_no_rate_cards(isolated_data_dir):
    from farecompare.fares.store import reset_cache
    reset_cache()
    result = CliRunner().invoke(app, ["cities"])
    assert result.exit_code == 2
    assert "No rate cards" in result.stdout


def test_cli_doctor_summarises_state(isolated_data_dir):
    _seed_rate_cards(isolated_data_dir)
    from farecompare.fares.store import reset_cache
    reset_cache()
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 0
    # 3 cards across 2 cities
    assert "3" in result.stdout
    assert "Cities covered" in result.stdout
    assert "Scrapers" in result.stdout


def test_cli_quote_renders_table_with_cheapest_marker(isolated_data_dir, monkeypatch):
    """Drive quote with a mocked estimate_fare so the test stays offline."""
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

    async def fake_estimate(origin, destination, **kw):
        return fake_result

    import farecompare.cli as cli_mod
    monkeypatch.setattr(cli_mod, "estimate_fare", fake_estimate)

    result = CliRunner().invoke(app, ["quote", "Novato, CA", "San Francisco, CA"])
    assert result.exit_code == 0
    assert "Lyft Standard" in result.stdout
    assert "Uber X" in result.stdout
    assert "Cheapest" in result.stdout
    assert "Cheapest" in result.stdout
    assert "★" in result.stdout  # cheapest marker
    assert "surge" in result.stdout.lower()


def test_cli_quote_handles_estimation_error(isolated_data_dir, monkeypatch):
    from farecompare.fares import FareEstimationError
    import farecompare.cli as cli_mod

    async def fail(origin, destination, **kw):
        raise FareEstimationError("origin is ~500 mi from any covered city")

    monkeypatch.setattr(cli_mod, "estimate_fare", fail)

    result = CliRunner().invoke(app, ["quote", "Antarctica", "Mars"])
    assert result.exit_code == 2
    assert "No estimate" in result.stdout
