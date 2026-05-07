"""Phase 0 smoke tests. Verifies the package imports, paths resolve, and the CLI loads."""

from __future__ import annotations

from typer.testing import CliRunner

import farecompare
from farecompare import paths
from farecompare.cli import app


def test_package_imports():
    assert farecompare.__version__ == "0.1.0"


def test_paths_resolve_to_repo_root(monkeypatch):
    """Test ROOT defaults to the repo, not whatever a previous test set FARECOMPARE_ROOT to."""
    monkeypatch.delenv("FARECOMPARE_ROOT", raising=False)
    import importlib

    importlib.reload(paths)
    assert paths.ROOT.is_dir()
    assert paths.ROOT.name == "FareChecker"
    assert paths.DATA_DIR == paths.ROOT / "data"


def test_ensure_dirs_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("FARECOMPARE_ROOT", str(tmp_path))
    # Re-import to pick up env override
    import importlib

    importlib.reload(paths)
    paths.ensure_dirs()
    paths.ensure_dirs()  # second call must not raise
    assert (tmp_path / "data" / "raw").is_dir()
    assert (tmp_path / "data" / "normalized").is_dir()
    assert (tmp_path / "data" / "cache").is_dir()


def test_cli_help():
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "farecompare" in result.stdout.lower()


def test_cli_version():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.stdout
