# FareCompare Accuracy Report

**Generated:** 2026-05-07T08:59:33+00:00
**Receipts evaluated:** 1 (1 produced an estimate, 0 skipped)

The PoC's stated accuracy goal is **within ~10–15% of actual non-surge prices**.
Surge, tolls, taxes, and dynamic pricing are not modeled in v1, so receipts that
included those will show larger error.

---

## Per-receipt results

| Origin → Destination | Tier | Actual | Estimated (low–high) | Error % | In range |
|---|---|---|---|---|---|
| Novato, CA → San Francisco, CA | uber_x | $77.95 | $61.73 ($56.79–$67.90) | -20.8% | ✗ |

---

## Summary

| Metric | Value |
|---|---|
| Receipts evaluated | 1 |
| Mean absolute error | 20.8% |
| Median (p50) absolute error | 20.8% |
| 90th-percentile absolute error | 20.8% |
| Within 10% of actual | 0 / 1 |
| Within 20% of actual | 0 / 1 |
| Actual fell in our low–high range | 0 / 1 |

---

## How to add more receipts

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
~$5–15 to the actual fare without changing the rate-card formula.

## Per-receipt context

**Novato, CA → San Francisco, CA (uber_x)** — Reference example from the prompt. Likely includes Golden Gate Bridge toll (~$9 southbound) and possible peak-hour surge — these are not modeled in v1, so a 15–25% gap is expected here. _Source: FareCompare prompt — original task screenshot_


