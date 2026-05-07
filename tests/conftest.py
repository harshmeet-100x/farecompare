"""Shared pytest fixtures.

The `isolated_data_dir` fixture redirects all data/cache writes into a tmp_path
so unit tests don't pollute the real `data/` tree. Loaded automatically for
every test that requests it."""

from __future__ import annotations

import importlib

import pytest


@pytest.fixture
def isolated_data_dir(tmp_path, monkeypatch):
    """Point FARECOMPARE_ROOT at tmp_path and reload paths so caches go to tmp.

    Reloads paths back at teardown so subsequent tests see the real repo root."""
    monkeypatch.setenv("FARECOMPARE_ROOT", str(tmp_path))
    from farecompare import paths

    importlib.reload(paths)
    paths.ensure_dirs()

    # Reset routing cache singletons so they pick up the new paths
    import farecompare.routing.nominatim as gc_mod
    import farecompare.routing.osrm as osrm_mod

    gc_mod._cache = None
    osrm_mod._cache = None

    yield tmp_path

    # Restore repo-root paths and reset cache singletons for any later test
    monkeypatch.delenv("FARECOMPARE_ROOT", raising=False)
    importlib.reload(paths)
    gc_mod._cache = None
    osrm_mod._cache = None
