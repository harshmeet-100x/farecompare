"""Pydantic output models for the fare estimation engine."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel

from farecompare.routing import Coordinates


class FareEstimate(BaseModel):
    service: str               # "uber" or "lyft"
    tier: str                  # canonical tier ID, e.g. "uber_x"
    tier_display_name: str     # e.g. "Uber X"
    fare_low: float
    fare_high: float
    point_estimate: float
    confidence: str            # carried over from the rate card
    surge_multiplier: float = 1.0  # always 1.0 in v1; reserved
    peak_hour_warning: bool
    rate_card_age_days: int


class FareEstimateResult(BaseModel):
    origin_address: str
    destination_address: str
    origin_coords: Coordinates
    destination_coords: Coordinates
    city_name: str
    distance_miles: float
    duration_minutes: float
    estimates: List[FareEstimate]
    cheapest: FareEstimate
    fastest_pickup: Optional[FareEstimate] = None  # null in v1, reserved
    warnings: List[str] = []
