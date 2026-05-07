"""Phase 3 orchestrator: raw entries → canonical RateCard JSON.

Run with `python -m farecompare.data.normalize`. Reads everything under
`data/raw/<source>/`, runs tier mapping + city unification + multi-source
reconciliation, and writes `data/normalized/rate_cards.json`. Unmatched
tier names go to `data/normalized/unmatched_tiers.json` so a human can
decide how to map them next pass."""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from typing import Iterable

from rich.console import Console
from rich.table import Table

from farecompare import paths
from farecompare.data.cities import is_national, resolve_cities
from farecompare.data.models import (
    NormalizationSummary,
    RateCard,
    UnmatchedTierRecord,
)
from farecompare.data.reconcile import reconcile
from farecompare.data.tiers import map_tier, service_for
from farecompare.log import get_logger
from farecompare.scrapers import names as registered_source_names
from farecompare.scrapers.models import RawRateCardEntry
from farecompare.scrapers.storage import RawStorage

logger = get_logger(__name__)
console = Console()


def _load_all_raw() -> list[RawRateCardEntry]:
    """Walk every registered source's raw dir and concatenate entries."""
    out: list[RawRateCardEntry] = []
    for source in registered_source_names():
        out.extend(RawStorage(source).all_entries())
    return out


def _bucket_by_city_and_tier(
    entries: Iterable[RawRateCardEntry],
    text_to_resolution: dict,
) -> tuple[
    dict[tuple[str, str], list[RawRateCardEntry]],
    list[UnmatchedTierRecord],
    int,
    int,
]:
    """Group entries by (city_id, canonical_tier). Returns:
      - the bucket map
      - unmatched-tier records
      - count of national entries excluded
      - count of entries skipped because their city couldn't be resolved
    """
    buckets: dict[tuple[str, str], list[RawRateCardEntry]] = defaultdict(list)
    unmatched_counts: dict[tuple[str, str, str, str], int] = Counter()
    excluded_national = 0
    skipped_unresolved = 0

    for entry in entries:
        if is_national(entry.city_text):
            excluded_national += 1
            continue
        resolution = text_to_resolution.get(entry.city_text.strip())
        if resolution is None:
            skipped_unresolved += 1
            continue

        canonical_tier = map_tier(entry.tier_text, entry.service_text)
        if canonical_tier is None:
            unmatched_counts[
                (entry.source, entry.source_url, entry.service_text, entry.tier_text)
            ] += 1
            continue

        buckets[(resolution.city_id, canonical_tier)].append(entry)

    unmatched = [
        UnmatchedTierRecord(
            source=src,
            source_url=src_url,
            service_text=service,
            tier_text=tier,
            seen_count=count,
        )
        for (src, src_url, service, tier), count in unmatched_counts.items()
    ]
    return buckets, unmatched, excluded_national, skipped_unresolved


async def normalize() -> tuple[list[RateCard], list[UnmatchedTierRecord], NormalizationSummary]:
    paths.ensure_dirs()

    raw = _load_all_raw()
    summary = NormalizationSummary(raw_entries_total=len(raw))
    if not raw:
        logger.warning("no raw entries found — run scrapers first (`make scrape`)")
        return [], [], summary

    # Phase 1: resolve cities up front so we only geocode each unique text once.
    unique_city_texts = sorted({e.city_text.strip() for e in raw if e.city_text.strip()})
    text_to_resolution, geocode_failures = await resolve_cities(unique_city_texts)
    if geocode_failures:
        logger.warning("%d city texts failed to geocode: %s", len(geocode_failures), geocode_failures[:5])

    # Phase 2: bucket by (city, tier)
    buckets, unmatched, excluded_national, skipped_unresolved = _bucket_by_city_and_tier(
        raw, text_to_resolution
    )
    summary.raw_entries_excluded_national = excluded_national
    summary.raw_entries_skipped = skipped_unresolved
    summary.unmatched_tiers = sum(u.seen_count for u in unmatched)

    # Phase 3: reconcile each bucket
    rate_cards: list[RateCard] = []
    cities_seen: set[str] = set()
    tiers_seen: set[str] = set()
    bucket_counts_per_city: dict[str, set[str]] = defaultdict(set)

    for (city_id, tier), bucket_entries in buckets.items():
        result = reconcile(bucket_entries)
        if result is None:
            continue

        # All entries in this bucket share the same city — pick one resolution.
        sample_text = bucket_entries[0].city_text.strip()
        resolution = text_to_resolution[sample_text]

        rate_card = RateCard(
            city_id=city_id,
            city_name=resolution.city_name,
            state=resolution.state,
            service=service_for(tier),
            tier=tier,
            base_fare=round(result["fields"]["base_fare"], 2),
            per_mile=round(result["fields"]["per_mile"], 2),
            per_minute=round(result["fields"]["per_minute"], 2),
            booking_fee=round(result["fields"]["booking_fee"], 2),
            minimum_fare=round(result["fields"]["minimum_fare"], 2),
            sources=result["sources"],
            confidence=result["confidence"],
            stale=result["stale"],
            last_updated=result["last_updated"],
        )
        rate_cards.append(rate_card)
        cities_seen.add(city_id)
        tiers_seen.add(tier)
        for src in result["sources"]:
            bucket_counts_per_city[city_id].add(src)

    summary.rate_cards = len(rate_cards)
    summary.cities = len(cities_seen)
    summary.tiers = len(tiers_seen)
    summary.confidence_high = sum(1 for r in rate_cards if r.confidence == "high")
    summary.confidence_medium = sum(1 for r in rate_cards if r.confidence == "medium")
    summary.confidence_low = sum(1 for r in rate_cards if r.confidence == "low")
    summary.stale_count = sum(1 for r in rate_cards if r.stale)
    summary.cities_with_one_source = sum(1 for srcs in bucket_counts_per_city.values() if len(srcs) <= 1)

    # Sort for stable output
    rate_cards.sort(key=lambda r: (r.city_name, r.service, r.tier))

    return rate_cards, unmatched, summary


def write_outputs(
    rate_cards: list[RateCard], unmatched: list[UnmatchedTierRecord]
) -> None:
    paths.ensure_dirs()
    payload = [r.model_dump(mode="json") for r in rate_cards]
    paths.RATE_CARDS.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    if unmatched:
        unmatched_payload = [u.model_dump(mode="json") for u in unmatched]
        paths.UNMATCHED_TIERS.write_text(
            json.dumps(unmatched_payload, indent=2, default=str), encoding="utf-8"
        )
    else:
        # Keep the file empty (but present) so downstream tooling can rely on it
        paths.UNMATCHED_TIERS.write_text("[]", encoding="utf-8")


def render_summary(summary: NormalizationSummary) -> None:
    console.print(
        f"\nNormalized [bold]{summary.rate_cards}[/bold] rate card entries "
        f"across [bold]{summary.cities}[/bold] cities and [bold]{summary.tiers}[/bold] tiers."
    )

    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="dim")
    table.add_column()
    table.add_row(
        "Confidence",
        f"high=[green]{summary.confidence_high}[/green] · "
        f"medium=[yellow]{summary.confidence_medium}[/yellow] · "
        f"low=[red]{summary.confidence_low}[/red]",
    )
    table.add_row("Stale entries", str(summary.stale_count))
    table.add_row(
        "Unmatched tier names",
        f"{summary.unmatched_tiers}"
        + (f" (see {paths.UNMATCHED_TIERS.relative_to(paths.ROOT)})" if summary.unmatched_tiers else ""),
    )
    table.add_row("Cities with only one source", str(summary.cities_with_one_source))
    table.add_row("Raw entries seen", str(summary.raw_entries_total))
    table.add_row("National-level entries excluded", str(summary.raw_entries_excluded_national))
    table.add_row("Entries dropped (city unresolved)", str(summary.raw_entries_skipped))
    console.print(table)
    console.print(f"\nOutput: [bold]{paths.RATE_CARDS}[/bold]")


async def _amain() -> int:
    rate_cards, unmatched, summary = await normalize()
    write_outputs(rate_cards, unmatched)
    render_summary(summary)
    return 0


def main() -> int:
    return asyncio.run(_amain())


if __name__ == "__main__":
    raise SystemExit(main())
