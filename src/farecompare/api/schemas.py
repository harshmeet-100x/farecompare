"""Request/response shapes for the HTTP API.

Most response models reuse the Phase 4 FareEstimateResult and the Phase 3
RateCard directly. This file only defines the request bodies and a couple of
endpoint-specific summaries (cities list, healthz)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class EstimateRequest(BaseModel):
    """Body for `POST /estimate`. Field aliases let the JS frontend send the
    natural `{"from": "...", "to": "..."}` shape (Python's `from` is reserved).

    `when` is optional — when present, peak-hour detection runs against that
    timestamp instead of "now". Affects only the high-end of the fare range
    (+10% non-peak vs +40% peak); the point estimate is unchanged because
    surge isn't modeled in v1."""

    origin: str = Field(alias="from", description="Free-form origin address")
    destination: str = Field(alias="to", description="Free-form destination address")
    when: Optional[datetime] = None

    model_config = {"populate_by_name": True}


class CitySummary(BaseModel):
    city_id: str
    city_name: str
    state: Optional[str] = None
    tier_count: int


class ScraperStatus(BaseModel):
    entries: int
    has_failures: bool
    status: str  # "ok" | "failures" | "not_run"


class HealthResponse(BaseModel):
    status: str
    rate_cards_loaded: int
    cities_covered: int
    data_freshness_days: Optional[int] = None  # newest card age in days
    oldest_card_days: Optional[int] = None
    stale_count: int
    scrapers_status: dict[str, ScraperStatus]
