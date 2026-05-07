# FareCompare PoC

Estimate Uber and Lyft ride fares across US cities given an origin and destination, without paid APIs and without authenticated rideshare APIs. Internal demo PoC.

## Goal

Given two addresses in any major US city, return estimated fare ranges for every Uber and Lyft service tier. Target accuracy: within ~10–15% of actual non-surge prices. **Surge is not modeled in v1** — only peak-hour warnings.

## Architecture

```
   public web pages              free OSS routing
        |                              |
        v                              v
   [scrapers] --> data/raw/      [Nominatim + OSRM]
        |                              |
        v                              v
  [normalize]  -->  data/normalized/rate_cards.json
                            |
                            v
                    [fare estimator]
                       /         \
                  [CLI]         [FastAPI]  <-- farecompare.html demo
```

Components:
- **`scrapers/`** — one module per public source (RideGuru, Uber Newsroom, Lyft Help, RidesharingDriver, RideWise). Polite scraping, resumable, per-page failure isolation.
- **`routing/`** — geocoding via Nominatim, driving distance/duration via OSRM. Disk-cached.
- **`data/normalize.py`** — multi-source reconciliation (median + recency-weighted), tier-name unification, city de-duplication, confidence scoring.
- **`fares/estimator.py`** — `fare = max(base + per_mile·d + per_minute·t + booking_fee, minimum_fare)` with peak-hour widening and per-tier ranges.
- **`api/`** — FastAPI server (`/estimate`, `/cities`, `/healthz`).
- **`cli.py`** — `farecompare quote / cities / doctor / scrape`.

## Data sources

| Source | Type | Coverage |
|---|---|---|
| RideGuru (`ride.guru`) | JS-rendered, Playwright | Both Uber and Lyft, hundreds of cities |
| Uber Newsroom + city pages | Static HTML | Uber, official rates per city |
| Lyft Help / city pages | Static HTML | Lyft, official rates per city |
| RidesharingDriver | Static HTML | Both, well-structured tables |
| RideWise (`getridewise.com`) | Static HTML | Both, sitemap-driven city enumeration |

All sources are public web pages. We respect `robots.txt`, throttle to one request every 2 seconds per host, identify ourselves with a real `From` header, and back off on 429/503.

## Accuracy expectations

- ~10–15% error vs actual paid prices in non-surge conditions.
- 30–50% error during real surge events (we don't see surge).
- Tracked in `accuracy_report.md` after Final Validation phase.

## Quickstart

```bash
make install        # uv sync + playwright install chromium
make scrape         # populate data/raw/
make normalize      # reconcile into data/normalized/rate_cards.json
make demo           # CLI quote: Novato, CA -> San Francisco, CA
make serve          # FastAPI on :8000 (open farecompare.html in a browser)
make test           # unit tests (no network)
make test-integration  # tests that hit Nominatim/OSRM
```

## What this PoC does NOT do

- No live surge multipliers (only peak-hour warnings).
- No real-time pickup ETAs.
- No promotional pricing (Uber One, Lyft Pink).
- No airport flat-rate zones.
- Coverage limited to cities present in scraped sources.
- Rate cards drift; re-scrape every 1–3 months.
