"""Shared logging setup. All modules call `get_logger(__name__)`."""

from __future__ import annotations

import logging
import os

from rich.logging import RichHandler

_CONFIGURED = False


def configure_logging(level: str | int | None = None) -> None:
    """Idempotent logging setup with a single RichHandler at the root logger."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    resolved_level = level or os.environ.get("FARECOMPARE_LOG_LEVEL", "INFO")
    logging.basicConfig(
        level=resolved_level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(rich_tracebacks=True, show_path=False, markup=True)],
    )
    # Quiet down noisy libraries
    for noisy in ("httpx", "httpcore", "urllib3", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    """Module-level logger. Safe to call before configure_logging — it's idempotent."""
    configure_logging()
    return logging.getLogger(name)
