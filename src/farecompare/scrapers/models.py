"""Pydantic models shared across all scrapers.

`RawRateCardEntry` is intentionally faithful to the source — fields are kept as
the source presents them. Normalization (tier name unification, city dedup,
multi-source reconciliation) happens in Phase 3, not here."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


class RawRateCardEntry(BaseModel):
    source: str
    source_url: str
    scraped_at: datetime
    city_text: str
    service_text: str
    tier_text: str
    base_fare: Optional[float] = None
    per_mile: Optional[float] = None
    per_minute: Optional[float] = None
    booking_fee: Optional[float] = None
    minimum_fare: Optional[float] = None
    raw_text: Optional[str] = None


class ScrapeSummary(BaseModel):
    source: str
    pages_total: int = 0
    pages_scraped: int = 0
    pages_cached: int = 0
    pages_failed: int = 0
    entries_total: int = 0
    duration_seconds: float = 0.0

    def render(self) -> str:
        return (
            f"[bold]{self.source}[/bold] · "
            f"{self.pages_total} pages · "
            f"[green]{self.pages_scraped} scraped[/green] · "
            f"[blue]{self.pages_cached} cached[/blue] · "
            f"[red]{self.pages_failed} failed[/red] · "
            f"[bold]{self.entries_total} entries[/bold] · "
            f"{self.duration_seconds:.1f}s"
        )


class FailureRecord(BaseModel):
    source: str
    url: str
    error_type: str
    message: str
    failed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
