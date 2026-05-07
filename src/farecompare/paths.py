"""Canonical paths so every module agrees where raw, normalized, and cached data live."""

from __future__ import annotations

import os
from pathlib import Path


def _project_root() -> Path:
    """Repo root, overridable via FARECOMPARE_ROOT for tests / containerized runs."""
    override = os.environ.get("FARECOMPARE_ROOT")
    if override:
        return Path(override).resolve()
    # src/farecompare/paths.py -> repo root is parents[2]
    return Path(__file__).resolve().parents[2]


ROOT = _project_root()
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
NORMALIZED_DIR = DATA_DIR / "normalized"
CACHE_DIR = DATA_DIR / "cache"
FIXTURES_DIR = ROOT / "tests" / "fixtures"

GEOCODE_CACHE = CACHE_DIR / "geocode.json"
ROUTES_CACHE = CACHE_DIR / "routes.json"
RATE_CARDS = NORMALIZED_DIR / "rate_cards.json"
UNMATCHED_TIERS = NORMALIZED_DIR / "unmatched_tiers.json"


def ensure_dirs() -> None:
    """Create all data subdirectories. Safe to call repeatedly."""
    for d in (DATA_DIR, RAW_DIR, NORMALIZED_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)
