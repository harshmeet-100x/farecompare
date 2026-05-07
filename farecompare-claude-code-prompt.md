# FareCompare PoC — Claude Code Prompts

A step-by-step prompt sequence to build a Proof-of-Concept that estimates Uber and Lyft ride fares across US cities using publicly-scraped rate cards. Designed to be pasted into Claude Code one phase at a time.

---

## Goal of the PoC

Build a tool that, given an origin and destination address in any major US city, returns estimated fare ranges for every Uber and Lyft service tier. Accuracy goal: within ~10–15% of actual non-surge prices. **Surge is not modeled in v1.** No paid APIs (no Google Maps). Stack: Python + Playwright + OSRM + Nominatim + FastAPI.

This is a PoC for internal demo, not a live consumer product. It does not use Uber's or Lyft's authenticated APIs. All data sources are public web pages.

---

## Important global rules to apply across every phase

Include these in your context whenever you prompt Claude Code:

1. Test with real cached HTML stored in `tests/fixtures/`, never hit live websites in tests.
2. If a scraper fails on a single page, log the failure and skip — never crash the whole scrape.
3. Data normalization must be re-runnable without re-scraping. Raw data → normalized data is a pure function.
4. Save cookies and session state per scraper if useful.
5. Never put scraping results, credentials, or API keys into git. Add `data/`, `.env`, `*.cache.json`, `tests/fixtures/*.html` to `.gitignore` from day one.
6. When unsure if a scraped tier name should map to a canonical tier, dump it to an `unmatched_tiers.json` file rather than guessing.
7. Polite scraping: 2-second delay between requests per host, rotate User-Agents from a small pool, respect robots.txt, back off on 429/503.
8. Idempotent scrapers: re-running mid-scrape should resume from cached files in `data/raw/`, not start over.
9. Use `pydantic` for all data models, `tenacity` for retries, `rich` for CLI output, `pytest` for tests.

---

## PHASE 0 — Project Setup

**Paste this into Claude Code first:**

> Create a new Python 3.11+ project called `farecompare-poc`. Set up the following:
>
> **Dependencies** (in `pyproject.toml`, use `uv` or `pip`):
> - `playwright` — for JS-rendered pages
> - `beautifulsoup4` — for HTML parsing
> - `httpx` — async HTTP client for static pages and APIs
> - `pydantic` — data models
> - `rich` — pretty CLI output and logging
> - `pytest` and `pytest-asyncio` — tests
> - `tenacity` — retries with exponential backoff
> - `fastapi` and `uvicorn` — for the HTTP API in Phase 6
> - `typer` — for the CLI
>
> **Folder structure:**
> ```
> farecompare-poc/
>   src/farecompare/
>     scrapers/        # one module per source website
>     routing/         # geocoding + driving distance/duration
>     fares/           # the fare estimation engine
>     data/            # normalization, schemas
>     api/             # FastAPI HTTP server
>     cli.py
>   tests/
>     fixtures/        # cached HTML for offline testing
>   data/
>     raw/             # scraped data, per source, per timestamp
>     normalized/      # cleaned, reconciled rate cards
>     cache/           # geocoding + routing cache
>   Makefile
>   README.md
>   .gitignore
>   pyproject.toml
> ```
>
> **Makefile targets:**
> - `make install` — installs dependencies and runs `playwright install chromium`
> - `make scrape` — runs all scrapers
> - `make normalize` — runs the normalizer
> - `make test` — runs pytest
> - `make serve` — starts the FastAPI server on port 8000
> - `make demo` — runs the CLI quote command on a sample route
>
> **README.md** should briefly explain: project goal (Uber/Lyft fare estimation PoC for US cities), architecture (scrapers → raw → normalize → fares engine → API/CLI), data sources used, and accuracy expectations (~10–15% in non-surge conditions, surge not modeled in v1).
>
> **.gitignore** must exclude: `data/`, `.env`, `*.cache.json`, `__pycache__/`, `.pytest_cache/`, `.venv/`, `tests/fixtures/*.html`, `node_modules/`.
>
> **Logging:** Configure `rich.logging.RichHandler` as the default for the package. All scrapers and the normalizer should use a module-level logger.
>
> Commit message: "feat: project scaffolding".

---

## PHASE 1 — Routing and Geocoding (free, no Google)

**Paste this into Claude Code:**

> Build the routing module in `src/farecompare/routing/`. We use OpenStreetMap services to avoid paying Google.
>
> **Two functions:**
>
> 1. `async def geocode(address: str) -> Coordinates`
>    - Uses Nominatim's public API: `https://nominatim.openstreetmap.org/search`
>    - Required: set a meaningful `User-Agent` header like `farecompare-poc/0.1 (contact: <your-email>)`
>    - Rate limit: max 1 request per second to Nominatim (their usage policy)
>    - Cache successful results to `data/cache/geocode.json` keyed by lowercased address
>    - Returns a Pydantic model `Coordinates(lat: float, lon: float, display_name: str)`
>    - Raises `GeocodeError` on no results
>
> 2. `async def route(origin: Coordinates, destination: Coordinates) -> RouteResult`
>    - Uses OSRM public demo server: `https://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}?overview=full&geometries=geojson`
>    - Cache results to `data/cache/routes.json` keyed by rounded coords
>    - Returns Pydantic model `RouteResult(distance_meters: float, duration_seconds: float, geometry: dict)`
>    - Provide a property `distance_miles` and `duration_minutes` for convenience
>
> Use `tenacity` for retries: 3 attempts, exponential backoff starting at 1 second, retry on network errors and 5xx, do not retry on 4xx.
>
> **Tests** (in `tests/test_routing.py`, marked as integration tests that hit real services, separated from unit tests):
> - 5 known routes:
>   - SFO → Downtown SF: ~13 miles, 20 min
>   - JFK → Times Square NYC: ~17 miles, 35 min
>   - LAX → Hollywood: ~12 miles, 25 min
>   - O'Hare ORD → The Loop Chicago: ~17 miles, 30 min
>   - Novato CA → San Francisco CA: ~27 miles, 40 min
> - Verify Nominatim returns coords within 0.05° of expected
> - Verify OSRM returns distance within 10% of expected
> - Mark these `@pytest.mark.integration` so they can be skipped in CI
>
> Add a CLI smoke test: `python -m farecompare.routing.cli "Novato, CA" "San Francisco, CA"` should print distance and duration.
>
> Commit message: "feat(routing): geocoding via Nominatim, routing via OSRM".

---

## PHASE 2 — Scraping Engine

This is the longest phase. Expect 2–3 rounds of iteration with Claude Code. Do this phase AFTER Phase 1 is fully working.

**Paste this into Claude Code:**

> Build the scraping engine in `src/farecompare/scrapers/`. Each source gets its own module exposing a class that implements `BaseScraper`:
>
> ```python
> class BaseScraper(ABC):
>     source_name: str
>     base_url: str
>
>     @abstractmethod
>     async def list_pages(self) -> List[str]:
>         """Return all URLs to scrape (city pages, articles, etc.)"""
>
>     @abstractmethod
>     async def scrape_page(self, url: str) -> List[RawRateCardEntry]:
>         """Scrape one page, return raw entries."""
>
>     async def run(self) -> None:
>         """Orchestrate: list pages, skip cached, scrape, save."""
> ```
>
> **`RawRateCardEntry` Pydantic model** (faithful to source, not normalized):
> ```python
> class RawRateCardEntry(BaseModel):
>     source: str            # e.g. "rideguru"
>     source_url: str
>     scraped_at: datetime
>     city_text: str         # raw, e.g. "San Francisco, CA"
>     service_text: str      # raw, e.g. "Uber"
>     tier_text: str         # raw, e.g. "UberX" or "Uber X"
>     base_fare: Optional[float]
>     per_mile: Optional[float]
>     per_minute: Optional[float]
>     booking_fee: Optional[float]
>     minimum_fare: Optional[float]
>     raw_text: Optional[str]   # original snippet for debugging
> ```
>
> **Sources to implement (in priority order):**
>
> ### 1. RideGuruScraper (highest yield, JS-rendered, use Playwright)
> - Base URL: `https://ride.guru/`
> - `list_pages()`: navigate to `https://ride.guru/cities`, extract every city page link
> - `scrape_page()`: load the city page with Playwright, wait for the rate-card table to render (`await page.wait_for_selector('table')`), extract rows with base/per-mile/per-minute/booking/minimum for each tier
> - Use Playwright with chromium, headless mode, viewport 1280x800
>
> ### 2. UberNewsroomScraper (static HTML, use httpx + BeautifulSoup)
> - Base URL: `https://www.uber.com/`
> - `list_pages()`: scrape the newsroom index for posts containing "rate" or "fare" in the title; also scan `uber.com/global/en/r/cities/`
> - `scrape_page()`: parse `<table>` elements first; if no table found, fall back to regex on prose: `r'\$(\d+\.\d{2})\s*per\s*mile'` and similar patterns
>
> ### 3. RidesharingDriverScraper (static HTML)
> - URLs: `https://www.ridesharingdriver.com/uber-rates-cost-fees/` and the Lyft equivalent
> - Has well-structured rate tables, easy to parse
>
> ### 4. RideWiseScraper (static HTML)
> - Pattern: `getridewise.com/us/[state]/[city]`
> - Find their sitemap.xml to enumerate city pages
> - Has clean structured data per city/tier
>
> **Polite scraping requirements (apply to ALL scrapers):**
> - 2-second delay between requests to the same host
> - Random User-Agent rotation from a pool of 5 realistic browser strings
> - Check `robots.txt` using `urllib.robotparser` before scraping any host
> - On HTTP 429 or 503: back off 60 seconds, retry up to 3 times, then skip the page
> - Identify yourself: include `From: <contact-email>` header
>
> **Resumability:**
> - Each scraper saves to `data/raw/[source_name]/[YYYY-MM-DD]/[url-slug].json`
> - Before scraping a URL, check if a file from the last 7 days already exists. If yes, skip.
> - At the end of `run()`, print a summary: pages_total, pages_scraped, pages_cached, pages_failed
>
> **Failure handling:**
> - Per-page errors are logged with the URL and exception, then the scraper moves on
> - Scraper-wide errors (auth, network down) abort the source but other sources continue
> - All failures are written to `data/raw/[source_name]/_failures.jsonl` for human review
>
> **Tests:**
> - Save real HTML responses to `tests/fixtures/[source]/` (a few representative pages per source)
> - Tests load fixtures and verify the scraper extracts the correct number of entries with the correct field values
> - Use `pytest-asyncio` for async tests
> - Do NOT make tests hit live websites
>
> **CLI:**
> - `python -m farecompare.scrapers.cli list-sources` — list available scrapers
> - `python -m farecompare.scrapers.cli run --source rideguru` — run one scraper
> - `python -m farecompare.scrapers.cli run --all` — run all scrapers sequentially
>
> Commit one source at a time: "feat(scrapers): add RideGuru scraper", etc.

---

## PHASE 3 — Normalization

**Paste this into Claude Code AFTER Phase 2 has produced raw data for at least 2 sources:**

> Build the normalizer in `src/farecompare/data/normalize.py`. It reads everything from `data/raw/` and produces a single clean dataset at `data/normalized/rate_cards.json`.
>
> **Steps the normalizer performs:**
>
> ### 1. Tier name unification
> Build a mapping table from raw tier names to canonical tier IDs. Canonical tiers:
> ```
> uber_x, uber_xl, uber_comfort, uber_black, uber_black_suv, uber_pet, uber_wav,
> lyft_standard, lyft_xl, lyft_lux, lyft_lux_black, lyft_lux_black_xl
> ```
> Mapping examples:
> - "UberX", "Uber X", "uber-x", "uberx" → `uber_x`
> - "Lyft", "Lyft Standard", "Standard Lyft" → `lyft_standard`
> - "Lyft XL" → `lyft_xl`
>
> Do case-insensitive matching with non-alphanumeric characters stripped. If a raw tier name doesn't match any canonical, append it to `data/normalized/unmatched_tiers.json` with the source URL and tier text — do NOT guess. Print a summary count of unmatched tiers at the end.
>
> ### 2. City unification
> For each unique `city_text` in raw data:
> - Geocode it using Phase 1's geocoder
> - Generate a `city_id` by rounding the lat/lng to 2 decimal places (e.g., "city_37.77_-122.42")
> - Cities within ~1km of each other resolve to the same `city_id`
> - Store `city_name` as the most-common human-readable name across sources
>
> ### 3. Multi-source reconciliation
> For each `(city_id, canonical_tier)` pair, you may have entries from up to 4 sources. Reconcile them:
> - Take the **median** of `base_fare`, `per_mile`, `per_minute`, `booking_fee`, `minimum_fare` across sources
> - Compute the spread (max - min) / median for each field
> - If max spread across all fields > 30%: mark `confidence = "low"`
> - 10–30% spread: `confidence = "medium"`
> - <10% spread or single source: `confidence = "high"`
> - If only one source: `confidence = "medium"` (single-source risk)
>
> ### 4. Recency weighting
> When sources disagree, weight by recency:
> - Scraped within last 30 days: weight 1.0
> - 30–180 days old: weight 0.5
> - Older than 180 days: weight 0.2 and add a `stale: true` flag
> - Compute weighted median, not plain median, when ages differ
>
> ### 5. Output
> Write to `data/normalized/rate_cards.json`:
> ```python
> class RateCard(BaseModel):
>     city_id: str
>     city_name: str
>     state: Optional[str]
>     service: Literal["uber", "lyft"]
>     tier: str  # canonical tier ID
>     base_fare: float
>     per_mile: float
>     per_minute: float
>     booking_fee: float
>     minimum_fare: float
>     sources: List[str]   # URLs used
>     confidence: Literal["high", "medium", "low"]
>     stale: bool
>     last_updated: datetime
> ```
>
> ### 6. CLI report
> `python -m farecompare.data.normalize` runs the pipeline and prints:
> ```
> Normalized N rate card entries across X cities and Y tiers.
> Confidence: high=A, medium=B, low=C
> Stale entries: D
> Unmatched tier names: E (see data/normalized/unmatched_tiers.json)
> Cities with only one source: F
> ```
>
> ### 7. Tests
> - Hand-craft a small set of raw entries with known reconciliation outcomes
> - Verify median calculation, spread/confidence assignment, recency weighting, tier mapping, and city ID generation
>
> Commit message: "feat(data): normalization pipeline with multi-source reconciliation".

---

## PHASE 4 — Fare Estimation Engine

**Paste this into Claude Code:**

> Build the fare estimation engine at `src/farecompare/fares/estimator.py`.
>
> **Main function:**
> ```python
> async def estimate_fare(
>     origin: str,
>     destination: str,
>     city_id: Optional[str] = None,
> ) -> FareEstimateResult:
> ```
>
> **Steps:**
> 1. Geocode origin and destination (Phase 1).
> 2. Get distance and duration via OSRM (Phase 1).
> 3. If `city_id` is None, find the closest city in the normalized rate cards database (smallest haversine distance from origin to any city centroid).
> 4. Load all `RateCard` rows for that city.
> 5. For each tier, compute the base fare:
>    ```
>    raw_fare = base_fare + (per_mile × miles) + (per_minute × minutes) + booking_fee
>    fare = max(raw_fare, minimum_fare)
>    ```
> 6. Build a range to communicate uncertainty honestly:
>    - low = fare × 0.92
>    - high = fare × 1.10
>    - During estimated peak hours (Mon–Fri 7–9am/5–7pm; Fri/Sat 9pm–2am), high = fare × 1.40 and add note "peak demand window"
>    - Confidence carried over from the rate card
>
> **Pydantic output:**
> ```python
> class FareEstimate(BaseModel):
>     service: str
>     tier: str
>     tier_display_name: str   # e.g. "Uber XL"
>     fare_low: float
>     fare_high: float
>     point_estimate: float
>     confidence: str
>     surge_multiplier: float = 1.0   # always 1.0 in v1; reserved for future
>     peak_hour_warning: bool
>     rate_card_age_days: int
>
> class FareEstimateResult(BaseModel):
>     origin_address: str
>     destination_address: str
>     origin_coords: Coordinates
>     destination_coords: Coordinates
>     city_name: str
>     distance_miles: float
>     duration_minutes: float
>     estimates: List[FareEstimate]
>     cheapest: FareEstimate
>     fastest_pickup: Optional[FareEstimate]   # null in v1, reserved
>     warnings: List[str]
> ```
>
> **Validation tests:**
> - 10 known recent rides (collect actual paid prices from Uber/Lyft receipts — start with the Novato → SF $77.95 UberX example from the original task, plus 9 more you find in screenshots, Reddit threads, or your own history).
> - Verify the formula produces a `point_estimate` within 15% of the actual price for non-surge rides.
> - Document accuracy in `README.md` as a table.
>
> **Edge cases to handle:**
> - Destination in a different city from origin → use origin's city rate card, log a warning
> - No rate card for the closest city → return error suggesting nearest covered city
> - Stale rate cards → still return estimate but include warning in `warnings`
>
> Commit message: "feat(fares): fare estimation engine with peak-hour warnings".

---

## PHASE 5 — CLI Demo

**Paste this into Claude Code:**

> Build a beautiful CLI in `src/farecompare/cli.py` using `typer` and `rich`.
>
> **Commands:**
>
> ### `farecompare quote <from> <to>`
> Output:
> ```
> Route: Novato, CA → San Francisco, CA
> Distance: 27.3 mi · Duration: 43 min · City: San Francisco
>
> ┌─────────────────────┬──────────┬────────┬─────────────┐
> │ Service             │ Estimate │ Conf   │ Notes       │
> ├─────────────────────┼──────────┼────────┼─────────────┤
> │ Uber X              │ $58–69   │ ●●●    │             │
> │ Uber XL             │ $89–106  │ ●●○    │             │
> │ Uber Comfort        │ $72–86   │ ●●●    │             │
> │ Uber Black          │ $145–172 │ ●●○    │             │
> │ Lyft Standard       │ $52–62   │ ●●●    │ ★ Cheapest  │
> │ Lyft XL             │ $76–91   │ ●●○    │             │
> │ Lyft Lux            │ $128–152 │ ●○○    │ stale data  │
> └─────────────────────┴──────────┴────────┴─────────────┘
>
> Cheapest: Lyft Standard ($52–62) — saves ~$11 vs Uber X
> ⚠ Surge not modeled in this PoC. Real prices may be 1.2–2.5x during peak demand.
> ```
>
> ### `farecompare cities`
> Lists all cities with rate card coverage. Sortable by `--sort=name|tier-count|confidence`.
>
> ### `farecompare doctor`
> Health check: counts rate cards loaded, ages, confidence breakdown, missing cities, scraper status.
>
> ### `farecompare scrape [--source X | --all]`
> Triggers scraping (delegates to Phase 2's CLI).
>
> Commit message: "feat(cli): rich CLI with quote, cities, and doctor commands".

---

## PHASE 6 — HTTP API + HTML Demo Wiring

**Paste this into Claude Code:**

> Build a FastAPI server at `src/farecompare/api/main.py`.
>
> **Endpoints:**
>
> ### `POST /estimate`
> Body:
> ```json
> { "from": "Novato, CA", "to": "San Francisco, CA" }
> ```
> Response: the `FareEstimateResult` Pydantic model from Phase 4.
>
> ### `GET /cities`
> Returns list of cities with rate card coverage:
> ```json
> [
>   { "city_id": "city_37.77_-122.42", "city_name": "San Francisco", "state": "CA", "tier_count": 9 },
>   ...
> ]
> ```
>
> ### `GET /healthz`
> Returns:
> ```json
> {
>   "status": "ok",
>   "rate_cards_loaded": 1847,
>   "cities_covered": 213,
>   "data_freshness_days": 3,
>   "scrapers_status": { "rideguru": "ok", "uber_newsroom": "ok", ... }
> }
> ```
>
> **Configuration:**
> - Run on port 8000
> - Enable CORS for all origins (it's a PoC, lock down later)
> - Load normalized rate cards into memory at startup
> - Add request logging via `rich` middleware
>
> **Then update the existing `farecompare.html` from the original task** (it has hardcoded Uber/Lyft data right now). Replace the hardcoded data with a `fetch('http://localhost:8000/estimate', ...)` call when the user clicks "Compare fares". Keep the same visual design — only the data wiring changes.
>
> Add a loading state to the comparison card while waiting for the API response. Handle errors gracefully: if the city isn't covered, show "We don't have rate cards for this area yet — try a major US city."
>
> **Tests:**
> - FastAPI's `TestClient` for endpoint tests
> - Mock the `estimate_fare` function so API tests don't hit Nominatim/OSRM
>
> Commit message: "feat(api): FastAPI server + HTML demo wired to live backend".

---

## Final Validation Phase (after all phases done)

**Paste this into Claude Code:**

> Now do an end-to-end validation. Pick 15 specific (origin, destination, actual_price) rides — find them in:
> - The screenshots from the original FareCompare task (Novato → SF examples)
> - Reddit posts in r/uber, r/lyft, r/uberdrivers (search "ride cost", "fare", "price" in major cities)
> - Your own ride history if available
>
> Cover at least 5 cities and at least 3 tiers (UberX, UberXL, Lyft Standard).
>
> Run each through the system and produce an `accuracy_report.md` table:
> ```
> | City | Origin → Dest | Tier | Actual | Estimated | Error % |
> |------|---------------|------|--------|-----------|---------|
> | SF   | Novato → SF   | UberX | $77.95 | $68 | -12.8% |
> | ...
> ```
>
> Add summary stats: mean absolute error %, p50, p90, count within 10%, count within 20%.
>
> Commit and push: "docs: end-to-end accuracy report".

---

## Tips for Working with Claude Code on This Project

- **Run phases sequentially.** Don't paste all phases at once. Each phase produces an artifact you should verify before continuing.
- **Phase 2 (scraping) needs the most iteration.** Expect 2–3 rounds of fixes. Some pages will block automation, some will have unexpected layouts. Budget half a day even though Claude Code is doing the typing.
- **Phase 3 (normalization) will be 80% right on first pass.** The remaining 20% is edge cases: Uber Comfort vs Uber Comfort Electric, ambiguous city names like Portland (OR vs ME), tier names you've never seen. Check `unmatched_tiers.json` and tell Claude Code what to map them to.
- **Don't trust the first scraper run on a new source.** Spot-check 5–10 entries against the source page manually. Numbers can be off if the parser grabbed the wrong column.
- **If a scraper hits a Cloudflare or bot-detection block,** ask Claude Code to switch to Playwright with `playwright-stealth` plugin, or pick a different source — don't sink hours into beating bot detection for a PoC.
- **Cache aggressively.** Geocoding and routing requests should hit the cache 95%+ of the time during testing. If Nominatim is slow, that's a sign the cache isn't being used.
- **Keep raw data forever, normalize repeatedly.** The normalization logic will change as you find edge cases. You don't want to re-scrape every time.

---

## Summary of What Each Phase Costs in Time

| Phase | Estimated Claude Code time | Your review time |
|-------|---------------------------|------------------|
| 0. Project setup | 5 min | 5 min |
| 1. Routing/geocoding | 30 min | 15 min |
| 2. Scraping engine | 3–5 hours | 1–2 hours |
| 3. Normalization | 1–2 hours | 30–45 min |
| 4. Fare engine | 30 min | 30 min (validating accuracy) |
| 5. CLI | 15 min | 5 min |
| 6. API + HTML wiring | 45 min | 15 min |
| Final validation | 1 hour | 1 hour |
| **Total** | **~8–11 hours** | **~4 hours** |

Realistic delivery: **1.5–2 working days** for one person running Claude Code with focused review. You end up with a working CLI + HTTP API + connected HTML demo that estimates fares within ~10–15% of real Uber/Lyft prices for non-surge rides in major US cities.

---

## What This PoC Does NOT Do (Be Honest with Nik)

- Does not show live surge multipliers (only peak-hour warnings)
- Does not show real-time pickup ETAs
- Does not include promotional pricing or subscription discounts (Uber One, Lyft Pink)
- Does not handle airport flat-rate zones
- Coverage limited to cities present in the scraped sources (~200 US cities, more in major metros)
- Rate cards drift over time and need re-scraping every 1–3 months
- Accuracy degrades to 30–50% off during real surge events

These are the upgrade paths after the PoC validates the concept.
