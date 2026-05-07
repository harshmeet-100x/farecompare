"""Multi-source reconciliation: pick a canonical fare from N source readings.

Algorithm per the prompt:
1. Compute a recency weight per reading (1.0 / 0.5 / 0.2 by age in days).
2. For each fare field (base, per_mile, per_minute, booking_fee, minimum_fare),
   compute the *weighted* median across the contributing readings that have
   that field set.
3. Spread = (max - min) / median per field.
4. Confidence = max-spread bucket: <10% high, 10-30% medium, >30% low.
5. Single-source readings → confidence = "medium" regardless of spread.
6. Stale flag = True iff any contributing reading's weight is the oldest bucket."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Optional

from farecompare.scrapers.models import RawRateCardEntry

WEIGHT_FRESH = 1.0   # < 30 days
WEIGHT_AGED = 0.5    # 30 – 180 days
WEIGHT_STALE = 0.2   # > 180 days


def age_days(scraped_at: datetime, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    if scraped_at.tzinfo is None:
        scraped_at = scraped_at.replace(tzinfo=timezone.utc)
    return max(0, (now - scraped_at).days)


def recency_weight(scraped_at: datetime, now: datetime | None = None) -> float:
    days = age_days(scraped_at, now=now)
    if days < 30:
        return WEIGHT_FRESH
    if days <= 180:
        return WEIGHT_AGED
    return WEIGHT_STALE


def weighted_median(values_with_weights: list[tuple[float, float]]) -> float:
    """Lower weighted median: smallest value where cumulative weight ≥ total/2.

    With one reading this is just the value. With many readings of equal weight
    this collapses to the standard median (lower of the two middle values)."""
    if not values_with_weights:
        raise ValueError("cannot take weighted median of empty input")
    sorted_vw = sorted(values_with_weights, key=lambda vw: vw[0])
    total = sum(w for _, w in sorted_vw)
    if total <= 0:
        # All weights zero — fall back to plain median value
        return sorted_vw[len(sorted_vw) // 2][0]
    target = total / 2
    cumulative = 0.0
    for value, weight in sorted_vw:
        cumulative += weight
        if cumulative >= target:
            return value
    return sorted_vw[-1][0]


def _spread(values: list[float], median: float) -> float:
    """Spread metric per the prompt: (max - min) / median, in [0, ∞).

    Single-value lists have spread 0. Median 0 with non-zero range → infinite
    spread, but in practice a 0 median means an actually-free field which we
    treat as zero spread to avoid spurious low-confidence flags."""
    if len(values) <= 1 or median == 0:
        return 0.0
    return (max(values) - min(values)) / median


def confidence_label(max_spread: float, source_count: int) -> str:
    if source_count <= 1:
        return "medium"
    if max_spread < 0.10:
        return "high"
    if max_spread <= 0.30:
        return "medium"
    return "low"


FareFields = ("base_fare", "per_mile", "per_minute", "booking_fee", "minimum_fare")


def reconcile(
    entries: Iterable[RawRateCardEntry],
    now: datetime | None = None,
) -> Optional[dict]:
    """Reconcile a group of raw entries (same city, same canonical tier) into
    a single dict of canonical fare values + metadata.

    Returns None if no entry contributes any usable fare data."""
    entry_list = [e for e in entries]
    if not entry_list:
        return None

    weights = [recency_weight(e.scraped_at, now=now) for e in entry_list]
    has_stale = any(w == WEIGHT_STALE for w in weights)

    field_medians: dict[str, float] = {}
    field_spreads: list[float] = []
    contributing_urls: list[str] = []

    for field in FareFields:
        pairs: list[tuple[float, float]] = []
        for entry, w in zip(entry_list, weights):
            v = getattr(entry, field)
            if v is None:
                continue
            pairs.append((float(v), w))
        if not pairs:
            field_medians[field] = 0.0
            continue
        median = weighted_median(pairs)
        field_medians[field] = median
        field_spreads.append(_spread([v for v, _ in pairs], median))

    if not any(field_medians[f] for f in FareFields):
        # No source contributed any fare data
        return None

    # All entries that touched ANY field count as contributing sources for
    # the confidence calculation.
    source_count = len({e.source_url for e in entry_list})
    contributing_urls = sorted({e.source_url for e in entry_list})

    max_spread = max(field_spreads) if field_spreads else 0.0
    return {
        "fields": field_medians,
        "spread": max_spread,
        "confidence": confidence_label(max_spread, source_count),
        "stale": has_stale,
        "sources": contributing_urls,
        "source_count": source_count,
        "last_updated": max(e.scraped_at for e in entry_list),
    }
