"""End-to-end accuracy validation.

Reads `tests/data/receipts.json` (a list of real (origin, destination, tier,
actual_price) tuples), runs each through the live estimator, computes the
absolute percent error, and writes `accuracy_report.md` at the repo root.

Run with:  uv run python scripts/validate_accuracy.py

To add more receipts, append entries to tests/data/receipts.json and re-run.
The format is documented in the file itself."""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

from rich.console import Console

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from farecompare.fares import FareEstimationError, estimate_fare  # noqa: E402

RECEIPTS_PATH = ROOT / "tests" / "data" / "receipts.json"
REPORT_PATH = ROOT / "accuracy_report.md"

console = Console()


async def _run_one(receipt: dict) -> dict:
    """Estimate a single receipt and return a result row."""
    origin = receipt["origin"]
    destination = receipt["destination"]
    requested_tier = receipt["tier"]
    actual = receipt["actual_price"]

    row = {
        "origin": origin,
        "destination": destination,
        "tier": requested_tier,
        "actual": actual,
        "estimated_point": None,
        "estimated_low": None,
        "estimated_high": None,
        "error_pct": None,
        "city": None,
        "distance_miles": None,
        "duration_minutes": None,
        "in_low_high_range": None,
        "error_note": None,
        "source": receipt.get("source", ""),
        "notes": receipt.get("notes", ""),
    }

    try:
        result = await estimate_fare(origin, destination)
    except FareEstimationError as exc:
        row["error_note"] = f"FareEstimationError: {exc}"
        return row
    except Exception as exc:
        row["error_note"] = f"{type(exc).__name__}: {exc}"
        return row

    row["city"] = result.city_name
    row["distance_miles"] = result.distance_miles
    row["duration_minutes"] = result.duration_minutes

    matching = [e for e in result.estimates if e.tier == requested_tier]
    if not matching:
        available = ", ".join(sorted({e.tier for e in result.estimates}))
        row["error_note"] = (
            f"tier {requested_tier!r} not in this city's rate card; available: {available}"
        )
        return row

    est = matching[0]
    row["estimated_point"] = est.point_estimate
    row["estimated_low"] = est.fare_low
    row["estimated_high"] = est.fare_high
    row["error_pct"] = (est.point_estimate - actual) / actual * 100
    row["in_low_high_range"] = est.fare_low <= actual <= est.fare_high
    return row


def _render_table_row(r: dict) -> str:
    if r["error_note"]:
        return (
            f"| {r['origin'][:30]} → {r['destination'][:30]} | {r['tier']} | "
            f"${r['actual']:.2f} | — | — | _{r['error_note'][:60]}_ |"
        )
    err = r["error_pct"]
    sign = "+" if err >= 0 else ""
    in_range = "✓" if r["in_low_high_range"] else "✗"
    return (
        f"| {r['origin'][:30]} → {r['destination'][:30]} | {r['tier']} | "
        f"${r['actual']:.2f} | ${r['estimated_point']:.2f} "
        f"(${r['estimated_low']:.2f}–${r['estimated_high']:.2f}) | "
        f"{sign}{err:.1f}% | {in_range} |"
    )


def _summary_stats(rows: list[dict]) -> dict:
    valid = [r for r in rows if r["error_pct"] is not None]
    abs_errors = [abs(r["error_pct"]) for r in valid]
    if not abs_errors:
        return {"n": 0, "mean_abs_err": None, "p50": None, "p90": None,
                "within_10": 0, "within_20": 0, "in_range_count": 0}
    in_range = sum(1 for r in valid if r["in_low_high_range"])
    return {
        "n": len(valid),
        "mean_abs_err": statistics.mean(abs_errors),
        "p50": statistics.median(abs_errors),
        "p90": (
            statistics.quantiles(abs_errors, n=10)[8]
            if len(abs_errors) >= 10
            else max(abs_errors)
        ),
        "within_10": sum(1 for e in abs_errors if e <= 10),
        "within_20": sum(1 for e in abs_errors if e <= 20),
        "in_range_count": in_range,
    }


def _render_report(rows: list[dict], stats: dict) -> str:
    n_total = len(rows)
    n_valid = stats["n"]
    n_failed = n_total - n_valid

    header = f"""# FareCompare Accuracy Report

**Generated:** {datetime.now(timezone.utc).isoformat(timespec="seconds")}
**Receipts evaluated:** {n_total} ({n_valid} produced an estimate, {n_failed} skipped)

The PoC's stated accuracy goal is **within ~10–15% of actual non-surge prices**.
Surge, tolls, taxes, and dynamic pricing are not modeled in v1, so receipts that
included those will show larger error.

---

## Per-receipt results

| Origin → Destination | Tier | Actual | Estimated (low–high) | Error % | In range |
|---|---|---|---|---|---|"""

    table = "\n".join(_render_table_row(r) for r in rows)

    if n_valid == 0:
        summary = """## Summary

No receipts produced a comparable estimate yet. To populate this report,
add entries to `tests/data/receipts.json` and re-run `make validate`."""
    else:
        summary = f"""## Summary

| Metric | Value |
|---|---|
| Receipts evaluated | {n_valid} |
| Mean absolute error | {stats['mean_abs_err']:.1f}% |
| Median (p50) absolute error | {stats['p50']:.1f}% |
| 90th-percentile absolute error | {stats['p90']:.1f}% |
| Within 10% of actual | {stats['within_10']} / {n_valid} |
| Within 20% of actual | {stats['within_20']} / {n_valid} |
| Actual fell in our low–high range | {stats['in_range_count']} / {n_valid} |"""

    notes_section = """## How to add more receipts

`tests/data/receipts.json` is a list of objects with these fields:

```json
{
  "origin": "Novato, CA",
  "destination": "San Francisco, CA",
  "tier": "uber_x",
  "actual_price": 77.95,
  "source": "screenshot from Uber receipts",
  "notes": "Friday 6pm — peak hour likely active"
}
```

Valid `tier` values: `uber_x`, `uber_xl`, `uber_comfort`, `uber_black`,
`uber_black_suv`, `uber_pet`, `uber_wav`, `lyft_standard`, `lyft_xl`,
`lyft_lux`, `lyft_lux_black`, `lyft_lux_black_xl`.

Re-run with `uv run python scripts/validate_accuracy.py` to regenerate this file.

The prompt asks for **15 receipts across ≥5 cities and ≥3 tiers**. Sources for receipts:
1. Uber/Lyft history screenshots from team rides
2. r/uber, r/lyft, r/uberdrivers — search for posts naming a specific origin, destination, tier, and price
3. News articles or blog posts that publish concrete test-ride data

Prefer non-surge, non-toll rides — those are the conditions the v1 estimator
targets. Tolls (Golden Gate Bridge, NYC tunnels, etc.) are not modeled and add
~$5–15 to the actual fare without changing the rate-card formula."""

    receipts_with_notes = [r for r in rows if r.get("notes")]
    if receipts_with_notes:
        notes_section += "\n\n## Per-receipt context\n\n"
        for r in receipts_with_notes:
            notes_section += (
                f"**{r['origin']} → {r['destination']} ({r['tier']})** — "
                f"{r['notes']}"
                + (f" _Source: {r['source']}_" if r['source'] else "")
                + "\n\n"
            )

    return f"{header}\n{table}\n\n---\n\n{summary}\n\n---\n\n{notes_section}\n"


async def _amain() -> int:
    if not RECEIPTS_PATH.exists():
        console.print(f"[red]No receipts file at[/red] {RECEIPTS_PATH}")
        return 2
    receipts = json.loads(RECEIPTS_PATH.read_text(encoding="utf-8"))
    if not receipts:
        console.print(f"[yellow]No receipts in[/yellow] {RECEIPTS_PATH}")

    rows: list[dict] = []
    for i, receipt in enumerate(receipts, 1):
        console.print(
            f"[dim]{i}/{len(receipts)}[/dim] {receipt['origin']} → {receipt['destination']} ({receipt['tier']})"
        )
        rows.append(await _run_one(receipt))

    stats = _summary_stats(rows)
    REPORT_PATH.write_text(_render_report(rows, stats), encoding="utf-8")
    console.print(f"\n[green]Wrote[/green] {REPORT_PATH}")
    if stats["n"] > 0:
        console.print(
            f"  n={stats['n']} · mean abs err {stats['mean_abs_err']:.1f}% · "
            f"in-range {stats['in_range_count']}/{stats['n']}"
        )
    return 0


def main() -> int:
    return asyncio.run(_amain())


if __name__ == "__main__":
    raise SystemExit(main())
