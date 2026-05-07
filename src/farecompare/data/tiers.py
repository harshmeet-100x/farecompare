"""Canonical tier IDs and the mapping from raw source tier text → canonical ID.

The mapping is case-insensitive after stripping non-alphanumeric characters.
"Black" is ambiguous (could be Uber Black, Uber Black SUV, or Lyft Lux Black)
so we disambiguate using the row's service_text.

The set of canonical IDs is fixed by the prompt's spec — keep it stable so
RateCard.tier values are interpretable across runs."""

from __future__ import annotations

import re
from typing import Optional

CANONICAL_TIERS: frozenset[str] = frozenset({
    "uber_x",
    "uber_xl",
    "uber_comfort",
    "uber_black",
    "uber_black_suv",
    "uber_pet",
    "uber_wav",
    "lyft_standard",
    "lyft_xl",
    "lyft_lux",
    "lyft_lux_black",
    "lyft_lux_black_xl",
})

# Pretty display names for CLI / API output. Keys are canonical IDs.
DISPLAY_NAMES: dict[str, str] = {
    "uber_x": "Uber X",
    "uber_xl": "Uber XL",
    "uber_comfort": "Uber Comfort",
    "uber_black": "Uber Black",
    "uber_black_suv": "Uber Black SUV",
    "uber_pet": "Uber Pet",
    "uber_wav": "Uber WAV",
    "lyft_standard": "Lyft Standard",
    "lyft_xl": "Lyft XL",
    "lyft_lux": "Lyft Lux",
    "lyft_lux_black": "Lyft Lux Black",
    "lyft_lux_black_xl": "Lyft Lux Black XL",
}

# Non-alphanumeric stripping pattern — runs on every raw tier text before lookup.
_STRIP = re.compile(r"[^a-z0-9]+")


def _norm(text: str) -> str:
    return _STRIP.sub("", text.lower())


# Maps normalized raw text → canonical ID. Service context is sometimes needed
# (e.g. "Black" alone) so the lookup function consults service_text too.
_UBER_MAP: dict[str, str] = {
    _norm(k): v
    for k, v in {
        "UberX": "uber_x",
        "Uber X": "uber_x",
        "uber-x": "uber_x",
        "uberx": "uber_x",
        "X": "uber_x",
        "UberXL": "uber_xl",
        "Uber XL": "uber_xl",
        "XL": "uber_xl",
        "Uber Comfort": "uber_comfort",
        "Comfort": "uber_comfort",
        "Uber Comfort Electric": "uber_comfort",
        "Uber Black": "uber_black",
        "Black": "uber_black",
        "Uber Black SUV": "uber_black_suv",
        "Black SUV": "uber_black_suv",
        "Uber Pet": "uber_pet",
        "Pet": "uber_pet",
        "Uber WAV": "uber_wav",
        "WAV": "uber_wav",
    }.items()
}

_LYFT_MAP: dict[str, str] = {
    _norm(k): v
    for k, v in {
        "Lyft": "lyft_standard",
        "Lyft Standard": "lyft_standard",
        "Standard Lyft": "lyft_standard",
        "Lyft Preferred": "lyft_standard",
        "Standard": "lyft_standard",
        "Lyft XL": "lyft_xl",
        "XL": "lyft_xl",
        "Lyft Lux": "lyft_lux",
        "Lux": "lyft_lux",
        "Lyft Lux Black": "lyft_lux_black",
        "Lux Black": "lyft_lux_black",
        "Black": "lyft_lux_black",  # On Lyft pages "Black" means Lyft Lux Black
        "Lyft Lux Black XL": "lyft_lux_black_xl",
        "Lux Black XL": "lyft_lux_black_xl",
    }.items()
}


def map_tier(tier_text: str, service_text: str) -> Optional[str]:
    """Return the canonical tier ID for (tier_text, service_text), or None.

    Service context is needed because "Black" and "XL" mean different tiers
    on Uber pages vs Lyft pages."""
    if not tier_text or not service_text:
        return None
    key = _norm(tier_text)
    if not key:
        return None

    service_lower = service_text.lower()
    if "uber" in service_lower:
        return _UBER_MAP.get(key)
    if "lyft" in service_lower:
        return _LYFT_MAP.get(key)
    return None


def display_name(canonical_id: str) -> str:
    return DISPLAY_NAMES.get(canonical_id, canonical_id)


def service_for(canonical_id: str) -> str:
    """Return 'uber' or 'lyft' for a canonical tier ID."""
    if canonical_id.startswith("uber_"):
        return "uber"
    if canonical_id.startswith("lyft_"):
        return "lyft"
    raise ValueError(f"unknown canonical tier: {canonical_id}")
