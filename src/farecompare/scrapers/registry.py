"""Source-name → BaseScraper subclass registry.

Each source module exposes a class and registers it via REGISTRY here. The
CLI looks up scrapers by name. Importing this module is enough to populate
the registry — no plugin discovery, no entry points."""

from __future__ import annotations

from typing import Type

from farecompare.scrapers.base import BaseScraper

REGISTRY: dict[str, Type[BaseScraper]] = {}


def register(cls: Type[BaseScraper]) -> Type[BaseScraper]:
    if not cls.source_name:
        raise RuntimeError(f"{cls.__name__} has no source_name")
    if cls.source_name in REGISTRY:
        raise RuntimeError(f"duplicate source name: {cls.source_name}")
    REGISTRY[cls.source_name] = cls
    return cls


def get(name: str) -> Type[BaseScraper]:
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown source {name!r}; available: {sorted(REGISTRY)}"
        ) from None


def names() -> list[str]:
    return sorted(REGISTRY)
