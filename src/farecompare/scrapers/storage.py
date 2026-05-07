"""Per-source raw-data storage and resumability.

Layout:
  data/raw/<source>/<YYYY-MM-DD>/<slug>.json    # one file per scraped URL
  data/raw/<source>/_failures.jsonl             # human-reviewable failure log

A scrape is resumable: before fetching a URL we check whether any file in the
last N days (default 7) already covers it. If so we treat it as cached and
skip. The slug is derived deterministically from the URL so the same URL maps
to the same filename across days."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from farecompare import paths
from farecompare.log import get_logger
from farecompare.scrapers.models import FailureRecord, RawRateCardEntry

logger = get_logger(__name__)

CACHE_VALID_DAYS = 7
_SLUG_SAFE = re.compile(r"[^a-z0-9]+")


def url_slug(url: str) -> str:
    """Filename-safe stable slug for a URL.

    Combines a normalized human-readable host+path tail with a short hash so
    that two URLs that flatten to the same path don't collide."""
    parsed = urlparse(url)
    path_tail = parsed.path.strip("/").replace("/", "_") or "root"
    if parsed.query:
        path_tail = f"{path_tail}__{parsed.query}"
    cleaned = _SLUG_SAFE.sub("-", path_tail.lower()).strip("-")[:80] or "root"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return f"{cleaned}-{digest}"


class RawStorage:
    """File-system store for one source.

    All paths live under data/raw/<source>/. The store is intentionally simple
    JSON-on-disk so a developer can spot-check or hand-edit raw entries
    without booting Python."""

    def __init__(self, source: str):
        self.source = source
        paths.ensure_dirs()
        self.source_dir = paths.RAW_DIR / source
        self.source_dir.mkdir(parents=True, exist_ok=True)
        self.failures_path = self.source_dir / "_failures.jsonl"

    # ---- cache lookup ----

    def cached_file(self, url: str, valid_days: int = CACHE_VALID_DAYS) -> Path | None:
        """Return the path to a recent cached scrape for `url`, or None."""
        slug = url_slug(url)
        cutoff = datetime.now(timezone.utc) - timedelta(days=valid_days)
        for date_dir in sorted(self.source_dir.glob("*"), reverse=True):
            if not date_dir.is_dir():
                continue
            try:
                date = datetime.strptime(date_dir.name, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if date < cutoff:
                break
            candidate = date_dir / f"{slug}.json"
            if candidate.exists():
                return candidate
        return None

    # ---- saving ----

    def _today_dir(self) -> Path:
        d = self.source_dir / datetime.now(timezone.utc).strftime("%Y-%m-%d")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save(self, url: str, entries: Iterable[RawRateCardEntry]) -> Path:
        path = self._today_dir() / f"{url_slug(url)}.json"
        payload = {
            "source": self.source,
            "url": url,
            "scraped_at": datetime.now(timezone.utc).isoformat(),
            "entries": [e.model_dump(mode="json") for e in entries],
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        tmp.replace(path)
        return path

    def record_failure(self, url: str, exc: BaseException) -> None:
        rec = FailureRecord(
            source=self.source,
            url=url,
            error_type=type(exc).__name__,
            message=str(exc)[:500],
        )
        with self.failures_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec.model_dump(mode="json"), default=str) + "\n")

    # ---- loading (used by Phase 3 normalizer) ----

    def all_entries(self) -> list[RawRateCardEntry]:
        out: list[RawRateCardEntry] = []
        for date_dir in self.source_dir.iterdir():
            if not date_dir.is_dir():
                continue
            for file in date_dir.glob("*.json"):
                try:
                    payload = json.loads(file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    logger.warning("could not decode %s — skipping", file)
                    continue
                for entry in payload.get("entries", []):
                    out.append(RawRateCardEntry(**entry))
        return out
