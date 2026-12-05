"""Tests for leakage-safe temporal cross-validation and evaluation artifacts."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting import diagnostics
from data.pipelines.sales_forecasting import train as sales_train
from tests.pipelines._sales_helpers import make_series_frame


@pytest.fixture(autouse=True)
def fast_random_forest(monkeypatch):
    """Keep the CV suite quick; production keeps the full PARAM_CANDIDATES."""

    monkeypatch.setattr(
        sales_train,
        "PARAM_CANDIDATES",
        (
            {"n_estimators": 10, "max_depth": 3, "min_samples_leaf": 1, "max_features": 1.0},
        ),
    )


@pytest.fixture
def train_frame():
    return make_series_frame("2016-01-01", 96)


# --------------------------------------------------------------------------- #
# Required: chronological order is preserved (no shuffling)
# --------------------------------------------------------------------------- #


def test_temporal_splits_preserve_chronological_order(train_frame):
    splits = diagnostics.temporal_splits(
        len(train_frame), n_splits=5, test_size=12
    )
    assert len(splits) == 5

    previous_max = -1
    for train_idx, val_idx in splits:
        # strictly increasing indices inside each block
        assert np.all(np.diff(train_idx) > 0)
        assert np.all(np.diff(val_idx) > 0)
        # no later training index appears before an earlier one, and the fold
        # boundary keeps every training index strictly before every val index
        assert int(train_idx.max()) < int(val_idx.min())
        assert set(train_idx.tolist()).isdisjoint(set(val_idx.tolist()))
        # growing window: each fold adds the previous validation block
        assert int(train_idx.min()) == 0
        assert int(train_idx.max()) > previous_max
        previous_max = int(train_idx.max())

    assert all(len(val_idx) == 12 for _, val_idx in splits)


def test_cross_validate_stores_chronological_fold_indices(train_frame):
    result = diagnostics.cross_validate_temporal(train_frame)
    for fold in result.folds:
        assert list(fold.train_indices) == sorted(fold.train_indices)
        assert list(fold.val_indices) == sorted(fold.val_indices)
        assert max(fold.train_indices) < min(fold.val_indices)


# --------------------------------------------------------------------------- #
# Happy paths
# --------------------------------------------------------------------------- #


def test_cross_validate_reports_mean_and_std_across_folds(train_frame):
    result = diagnostics.cross_validate_temporal(
        train_frame, n_splits=5, test_size=12
    )
    assert len(result.folds) == 5
    sizes = [fold.train_size for fold in result.folds]
    assert sizes == sorted(sizes)
    assert len(set(sizes)) == 5
    assert result.mean_train_rmse_usd > 0
    assert result.mean_val_rmse_usd > 0
    assert result.std_train_rmse_usd >= 0
    assert result.std_val_rmse_usd >= 0
    assert result.mean_val_mae_usd > 0


def test_learning_curve_points_have_finite_errors(train_frame):
    result = diagnostics.cross_validate_temporal(train_frame)
    for fold in result.folds:
        for attr in ("train_rmse_usd", "train_mae_usd", "val_rmse_usd", "val_mae_usd"):
            assert math.isfinite(getattr(fold, attr))


def test_diagnosis_returns_a_supported_label(train_frame):
    result = diagnostics.cross_validate_temporal(train_frame)
    diagnosis = diagnostics.diagnose(result)
    assert diagnosis["label"] in {"well fitted", "underfitting", "overfitting"}
    assert math.isfinite(diagnosis["gap_ratio"])
    assert diagnosis["corrective_action"]


# --------------------------------------------------------------------------- #
# Edge cases
# --------------------------------------------------------------------------- #


def test_first_fold_drops_only_the_lag_warmup(train_frame):
    result = diagnostics.cross_validate_temporal(train_frame)
    first = result.folds[0]
    assert first.usable_train_size == first.train_size - 12
    assert first.usable_train_size > 0


def test_last_validation_block_ends_at_training_end(train_frame):
    result = diagnostics.cross_validate_temporal(train_frame)
    assert result.folds[-1].val_end == train_frame.index[-1]
    assert result.folds[-1].val_size == 12


# --------------------------------------------------------------------------- #
# Leakage safeguard
# --------------------------------------------------------------------------- #


def test_mutating_validation_actuals_does_not_change_predictions(train_frame):
    baseline = diagnostics.cross_validate_temporal(train_frame)
    last = baseline.folds[-1]

    mutated = train_frame.copy()
    mutated.loc[last.val_start : last.val_end, "revenue_usd"] *= 3.0
    changed = diagnostics.cross_validate_temporal(mutated)

    for before, after in zip(baseline.folds, changed.folds):
        np.testing.assert_allclose(before.val_predictions, after.val_predictions)

    # The metrics *do* read the actuals, so the last fold's error must move.
    assert changed.folds[-1].val_rmse_usd != baseline.folds[-1].val_rmse_usd


# --------------------------------------------------------------------------- #
# Failure cases
# --------------------------------------------------------------------------- #


def test_rejects_unsorted_training_frame():
    unsorted = make_series_frame("2016-01-01", 72).iloc[::-1]
    with pytest.raises(diagnostics.DiagnosticsError, match="sorted"):
        diagnostics.cross_validate_temporal(unsorted)


def test_rejects_empty_training_frame():
    empty = make_series_frame("2016-01-01", 0)
    with pytest.raises(diagnostics.DiagnosticsError, match="empty"):
        diagnostics.cross_validate_temporal(empty)


def test_rejects_too_few_months_for_requested_folds():
    with pytest.raises(diagnostics.DiagnosticsError, match="more than"):
        diagnostics.temporal_splits(20, n_splits=5, test_size=12)


def test_rejects_single_fold():
    with pytest.raises(diagnostics.DiagnosticsError, match="At least 2 folds"):
        diagnostics.temporal_splits(96, n_splits=1, test_size=12)


# --------------------------------------------------------------------------- #
# Artifact generation
# --------------------------------------------------------------------------- #


def test_report_and_learning_curve_are_written(train_frame, tmp_path):
    result = diagnostics.cross_validate_temporal(train_frame)
    diagnosis = diagnostics.diagnose(result)

    report = diagnostics.render_evaluation_report(
        result, diagnosis, tmp_path / "evaluation_report.md"
    )
    assert report.exists() and report.stat().st_size > 0
    text = report.read_text(encoding="utf-8")
    assert "Diagnosis" in text
    assert diagnosis["label"] in text
    assert "Mean +/- standard deviation" in text

    curve = diagnostics.save_learning_curve(result, tmp_path / "learning_curve.png")
    assert curve.exists() and curve.stat().st_size > 0
