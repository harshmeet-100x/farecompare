"""Tests for the Phase 8 validation script.

We don't run the live estimator here — we drive `_summary_stats` and
`_render_report` with hand-crafted result rows."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_accuracy.py"


def _load_validate_module():
    """Load scripts/validate_accuracy.py as a module since `scripts/` isn't a package."""
    spec = importlib.util.spec_from_file_location("validate_accuracy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["validate_accuracy"] = module
    spec.loader.exec_module(module)
    return module


def _row(**overrides):
    base = dict(
        origin="A", destination="B", tier="uber_x", actual=50.0,
        estimated_point=55.0, estimated_low=50.6, estimated_high=60.5,
        error_pct=10.0, city="X", distance_miles=5.0, duration_minutes=15.0,
        in_low_high_range=True, error_note=None, source="", notes="",
    )
    base.update(overrides)
    return base


def test_summary_stats_aggregates_correctly():
    mod = _load_validate_module()
    rows = [
        _row(error_pct=5.0, in_low_high_range=True),
        _row(error_pct=-12.0, in_low_high_range=True),
        _row(error_pct=25.0, in_low_high_range=False),
        _row(error_pct=None, error_note="something failed"),  # excluded
    ]
    stats = mod._summary_stats(rows)
    assert stats["n"] == 3
    assert stats["mean_abs_err"] == 14.0  # mean of |5|, |12|, |25|
    assert stats["p50"] == 12.0
    assert stats["within_10"] == 1   # only the 5% one
    assert stats["within_20"] == 2   # the 5% and 12% ones
    assert stats["in_range_count"] == 2


def test_summary_stats_handles_no_valid_rows():
    mod = _load_validate_module()
    stats = mod._summary_stats([_row(error_pct=None, error_note="boom")])
    assert stats["n"] == 0
    assert stats["mean_abs_err"] is None


def test_render_report_includes_table_and_summary():
    mod = _load_validate_module()
    rows = [_row(error_pct=12.5, actual=50.0, estimated_point=56.25)]
    stats = mod._summary_stats(rows)
    report = mod._render_report(rows, stats)
    assert "FareCompare Accuracy Report" in report
    assert "$50.00" in report
    assert "12.5%" in report
    assert "Mean absolute error" in report


def test_render_report_handles_failed_rows():
    mod = _load_validate_module()
    rows = [_row(
        estimated_point=None, estimated_low=None, estimated_high=None,
        error_pct=None, error_note="tier 'uber_pet' not in this city's rate card",
    )]
    stats = mod._summary_stats(rows)
    report = mod._render_report(rows, stats)
    assert "tier 'uber_pet'" in report
    assert "No receipts produced a comparable estimate" in report
