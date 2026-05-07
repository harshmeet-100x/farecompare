"""Pydantic models for the normalized output of Phase 3."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel


class RateCard(BaseModel):
    """One canonical, reconciled rate card for a (city, tier) pair."""

    city_id: str
    city_name: str
    state: Optional[str] = None
    service: Literal["uber", "lyft"]
    tier: str  # canonical tier ID, e.g. "uber_x"
    base_fare: float
    per_mile: float
    per_minute: float
    booking_fee: float
    minimum_fare: float
    sources: List[str]  # source URLs that contributed
    confidence: Literal["high", "medium", "low"]
    stale: bool
    last_updated: datetime


class UnmatchedTierRecord(BaseModel):
    """One tier name that didn't match any canonical mapping."""

    source: str
    source_url: str
    service_text: str
    tier_text: str
    seen_count: int = 1


class NormalizationSummary(BaseModel):
    rate_cards: int = 0
    cities: int = 0
    tiers: int = 0
    confidence_high: int = 0
    confidence_medium: int = 0
    confidence_low: int = 0
    stale_count: int = 0
    unmatched_tiers: int = 0
    cities_with_one_source: int = 0
    raw_entries_total: int = 0
    raw_entries_skipped: int = 0
    raw_entries_excluded_national: int = 0
