"""Shared HTML/text parsing helpers used by multiple scrapers.

Each scraper still owns its source-specific selectors, but the regex helpers
here recognise the common shapes — "$1.25 per mile", "minimum fare $7.99",
"booking fee: $2.55" — that show up across most sources."""

from __future__ import annotations

import re
from typing import Optional

# Captures the dollar value in patterns like "$1.25 per mile" or "$1.25/mi".
PER_MILE_RE = re.compile(
    r"\$?\s*(\d+(?:\.\d{1,2})?)\s*(?:per\s*mile|/\s*mi(?:le)?\b)",
    re.IGNORECASE,
)
PER_MINUTE_RE = re.compile(
    r"\$?\s*(\d+(?:\.\d{1,2})?)\s*(?:per\s*minute|per\s*min\b|/\s*min(?:ute)?\b)",
    re.IGNORECASE,
)
BASE_FARE_RE = re.compile(
    r"(?:base(?:\s*fare)?|booking\s*fare|flag(?:\s*drop)?)[^\$\d]{0,20}\$?\s*(\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
BOOKING_FEE_RE = re.compile(
    r"(?:booking|service|safe[\s-]*ride|trust\s*&\s*safety)\s*fee[^\$\d]{0,20}\$?\s*(\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
MINIMUM_FARE_RE = re.compile(
    r"(?:minimum(?:\s*fare)?|min(?:\.|imum)?\s*fare)[^\$\d]{0,20}\$?\s*(\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)


def _first(pattern: re.Pattern, text: str) -> Optional[float]:
    m = pattern.search(text)
    return float(m.group(1)) if m else None


def extract_fares_from_text(text: str) -> dict:
    """Run all known regexes against `text`, return dict of optional floats.

    Returned keys are: base_fare, per_mile, per_minute, booking_fee, minimum_fare.
    Values are floats or None when not found. Source-specific scrapers should
    prefer structured table parsing where available and only fall back to this
    for prose paragraphs."""
    return {
        "base_fare": _first(BASE_FARE_RE, text),
        "per_mile": _first(PER_MILE_RE, text),
        "per_minute": _first(PER_MINUTE_RE, text),
        "booking_fee": _first(BOOKING_FEE_RE, text),
        "minimum_fare": _first(MINIMUM_FARE_RE, text),
    }


def parse_dollar(value: str | None) -> Optional[float]:
    """Parse '$1.25', '1.25', '$1.25/mi', '— ', etc. — return None on failure."""
    if value is None:
        return None
    cleaned = value.strip().replace(",", "")
    m = re.search(r"(\d+(?:\.\d{1,2})?)", cleaned)
    return float(m.group(1)) if m else None
