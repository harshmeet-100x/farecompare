"""FastAPI server for the FareCompare PoC.

Endpoints:
- POST /estimate  — fare estimate for a (from, to) pair
- GET  /cities    — list of cities with rate-card coverage
- GET  /healthz   — status + rate-card freshness + scraper readiness

CORS is wide open (it's an internal demo). Rate cards are loaded into memory
at startup, then served from there. Request logging goes through the shared
rich logger."""

from __future__ import annotations

import time
from collections import Counter
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from farecompare.api.schemas import (
    CitySummary,
    EstimateRequest,
    HealthResponse,
    ScraperStatus,
)
from farecompare.fares import FareEstimateResult, FareEstimationError, estimate_fare
from farecompare.fares.estimator import card_age_days
from farecompare.fares.store import load_rate_cards, reset_cache
from farecompare.log import get_logger
from farecompare.routing import Coordinates, GeocodeError, reverse, search
from farecompare.scrapers import names as registered_source_names
from farecompare.scrapers.storage import RawStorage

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load rate cards once at startup so request handlers don't pay for it."""
    reset_cache()
    cards = load_rate_cards()
    logger.info("startup: %d rate cards across %d cities", len(cards), len({c.city_id for c in cards}))
    yield
    logger.info("shutdown")


app = FastAPI(
    title="FareCompare PoC",
    version="0.1.0",
    description="Estimate Uber and Lyft fares from publicly-scraped rate cards.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    allow_credentials=False,
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.monotonic()
    response = await call_next(request)
    elapsed_ms = (time.monotonic() - start) * 1000
    logger.info(
        "%s %s → %d (%.0f ms)",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


# ---------- endpoints ----------


@app.post("/estimate", response_model=FareEstimateResult)
async def post_estimate(req: EstimateRequest) -> FareEstimateResult:
    try:
        return await estimate_fare(req.origin, req.destination, when=req.when)
    except GeocodeError as exc:
        raise HTTPException(status_code=400, detail=f"address could not be resolved: {exc}")
    except FareEstimationError as exc:
        # The HTML demo treats this as "no coverage" and shows a friendly message.
        raise HTTPException(status_code=422, detail=str(exc))


@app.get("/cities", response_model=list[CitySummary])
async def get_cities() -> list[CitySummary]:
    cards = load_rate_cards()
    by_city: dict[str, dict] = {}
    for c in cards:
        agg = by_city.setdefault(
            c.city_id,
            {"city_name": c.city_name, "state": c.state, "tier_count": 0},
        )
        agg["tier_count"] += 1

    return [
        CitySummary(city_id=cid, **info)
        for cid, info in sorted(by_city.items(), key=lambda kv: kv[1]["city_name"])
    ]


@app.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    cards = load_rate_cards()
    ages = [card_age_days(c) for c in cards] if cards else []

    scraper_status: dict[str, ScraperStatus] = {}
    for name in registered_source_names():
        storage = RawStorage(name)
        entries = storage.all_entries()
        had_failures = (
            storage.failures_path.exists() and storage.failures_path.stat().st_size > 0
        )
        if entries:
            label = "ok"
        elif had_failures:
            label = "failures"
        else:
            label = "not_run"
        scraper_status[name] = ScraperStatus(
            entries=len(entries), has_failures=had_failures, status=label
        )

    return HealthResponse(
        status="ok" if cards else "no_data",
        rate_cards_loaded=len(cards),
        cities_covered=len({c.city_id for c in cards}),
        data_freshness_days=min(ages) if ages else None,
        oldest_card_days=max(ages) if ages else None,
        stale_count=sum(1 for c in cards if c.stale),
        scrapers_status=scraper_status,
    )


@app.get("/search", response_model=list[Coordinates])
async def get_search(q: str, limit: int = 5) -> list[Coordinates]:
    """Address autocomplete via Nominatim. Returns up to `limit` US-only matches.

    Proxied through our backend so the throttle, headers, and User-Agent stay
    correct (browsers can't set User-Agent, which violates Nominatim's TOS)."""
    if not q or len(q.strip()) < 3:
        return []
    if limit < 1 or limit > 10:
        limit = 5
    return await search(q, limit=limit)


@app.get("/reverse", response_model=Coordinates)
async def get_reverse(lat: float, lon: float) -> Coordinates:
    """Map-pin → address. Used when a user clicks the map to pin pickup/dest."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=400, detail="lat/lon out of range")
    try:
        return await reverse(lat, lon)
    except GeocodeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/")
async def root() -> JSONResponse:
    return JSONResponse(
        {
            "name": "FareCompare PoC",
            "version": "0.1.0",
            "endpoints": [
                "POST /estimate",
                "GET /cities",
                "GET /healthz",
                "GET /search?q=...",
                "GET /reverse?lat=...&lon=...",
            ],
        }
    )
