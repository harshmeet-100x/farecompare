"""Simple JSON-backed key/value cache for geocoding and routing.

Single-process and async-safe via an asyncio.Lock. Persists the whole map on
each write — fine for the PoC's sub-thousand-entry caches; we'd switch to
SQLite if entry count grows."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from farecompare.log import get_logger

logger = get_logger(__name__)


class JsonCache:
    def __init__(self, path: Path):
        self.path = path
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None

    def _load_sync(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("cache file %s was corrupt; starting fresh", self.path)
            return {}

    async def _ensure_loaded(self) -> None:
        if self._data is None:
            self._data = self._load_sync()

    async def get(self, key: str) -> Any | None:
        async with self._lock:
            await self._ensure_loaded()
            assert self._data is not None
            return self._data.get(key)

    async def set(self, key: str, value: Any) -> None:
        async with self._lock:
            await self._ensure_loaded()
            assert self._data is not None
            self._data[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            tmp.replace(self.path)

    def reset(self) -> None:
        """Drop in-memory state — tests use this after monkeypatching FARECOMPARE_ROOT."""
        self._data = None
