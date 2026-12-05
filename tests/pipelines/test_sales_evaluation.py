"""Tests for MSE/PSI/Gini/K2 metrics, intervals and coverage."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting import evaluate


# --------------------------------------------------------------------------- #
# Happy paths
# --------------------------------------------------------------------------- #


def test_regression_metrics_match_hand_computation():
    actual = [100.0, 200.0, 300.0]
    predicted = [110.0, 180.0, 330.0]
    metrics = evaluate.regression_metrics(actual, predicted)

    assert metrics["mse_usd2"] == pytest.approx(1400.0 / 3.0)
    assert metrics["rmse_usd"] == pytest.approx(math.sqrt(1400.0 / 3.0))
    assert metrics["mae_usd"] == pytest.approx(20.0)
    assert metrics["r2"] == pytest.approx(1.0 - 1400.0 / 20000.0)
    assert metrics["mean_signed_error_usd"] == pytest.approx(20.0 / 3.0)
    assert metrics["normalised_mse_pct"] == pytest.approx(100.0 * (1400.0 / 3.0) / 200.0**2)
    assert metrics["rmse_pct_mean_revenue"] == pytest.approx(
        100.0 * math.sqrt(1400.0 / 3.0) / 200.0
    )
    assert metrics["n_observations"] == 3


def test_normalised_gini_rewards_perfect_ordering():
    actual = np.array([100.0, 200.0, 300.0, 400.0])
    assert evaluate.normalised_gini(actual, actual) == pytest.approx(1.0)
    assert evaluate.normalised_gini(actual, actual[::-1]) < 0.5


def test_psi_is_zero_for_identical_distributions():
    values = np.arange(100, dtype=float)
    result = evaluate.population_stability_index(values, values, bins=10)
    assert result["psi"] == pytest.approx(0.0, abs=1e-12)


def test_k2_reports_a_normality_statistic_and_p_value():
    residuals = [-2.1, -1.2, -0.8, -0.3, 0.1, 0.4, 0.9, 1.4, 1.9, 2.2]
    result = evaluate.dagostino_k2(residuals)
    assert math.isfinite(result["k2_statistic"])
    assert 0.0 <= result["k2_p_value"] <= 1.0
    assert "normality" in result["k2_definition"]


def test_empirical_interval_uses_requested_quantiles():
    residuals = list(range(-50, 51))
    interval = evaluate.empirical_interval(residuals, level=0.90)
    lower, upper = np.quantile(residuals, [0.05, 0.95])
    assert interval["residual_lower_quantile"] == pytest.approx(lower)
    assert interval["residual_upper_quantile"] == pytest.approx(upper)
    assert interval["level"] == 0.90


def test_full_metric_report_contains_all_required_components():
    rng = np.random.default_rng(42)
    actual = 1_000_000 + rng.normal(0, 20_000, 24)
    predicted = actual + rng.normal(0, 15_000, 24)
    reference = 1_000_000 + rng.normal(0, 20_000, 96)
    interval = evaluate.empirical_interval(actual - predicted, level=0.90)

    report = evaluate.full_metric_report(
        actual, predicted, reference_revenue=reference, interval=interval
    )
    assert {"accuracy", "psi_revenue", "gini_normalised", "k2", "interval"} <= set(report)
    assert report["business_line_mix_psi"]["available"] is False
    assert report["business_line_mix_psi"]["value"] is None
    assert "reason" in report["business_line_mix_psi"]
    assert 0.0 <= report["interval"]["coverage"] <= 1.0


# --------------------------------------------------------------------------- #
# Edge cases
# --------------------------------------------------------------------------- #


def test_psi_stays_finite_when_current_data_fills_one_bin():
    reference = np.arange(0, 100, dtype=float)
    current = np.full(50, 1_000_000.0)
    result = evaluate.population_stability_index(reference, current, bins=10)
    assert math.isfinite(result["psi"])


def test_degenerate_reference_distribution_returns_zero_psi():
    result = evaluate.population_stability_index(
        np.full(20, 5.0), np.full(20, 5.0), bins=10
    )
    assert result["psi"] == 0.0


def test_tied_predictions_give_a_deterministic_gini():
    actual = np.array([100.0, 300.0, 200.0, 400.0])
    predicted = np.full(4, 250.0)
    first = evaluate.normalised_gini(actual, predicted)
    second = evaluate.normalised_gini(actual, predicted)
    assert first == second
    assert math.isfinite(first)


def test_interval_lower_bound_is_clipped_at_zero():
    interval = {"residual_lower_quantile": -200.0, "residual_upper_quantile": 100.0}
    lower, upper = evaluate.apply_interval([50.0], interval, clip_lower_at_zero=True)
    assert lower[0] == 0.0
    assert upper[0] == 150.0


def test_coverage_counts_observations_inside_the_band():
    coverage = evaluate.interval_coverage(
        actual=[100, 200, 300], lower=[90, 250, 280], upper=[110, 260, 320]
    )
    assert coverage["coverage"] == pytest.approx(2.0 / 3.0)
    assert coverage["mean_width_usd"] == pytest.approx((20 + 10 + 40) / 3.0)


def test_constant_residuals_make_k2_undefined_but_safe():
    result = evaluate.dagostino_k2([1.0] * 10)
    assert math.isnan(result["k2_statistic"])
    assert "undefined" in result["k2_note"]


# --------------------------------------------------------------------------- #
# Failure cases
# --------------------------------------------------------------------------- #


def test_regression_metrics_rejects_length_mismatch():
    with pytest.raises(evaluate.MetricError, match="Length mismatch"):
        evaluate.regression_metrics([1.0, 2.0], [1.0])


def test_regression_metrics_rejects_empty_input():
    with pytest.raises(evaluate.MetricError, match="empty"):
        evaluate.regression_metrics([], [])


def test_regression_metrics_rejects_non_finite_values():
    with pytest.raises(evaluate.MetricError, match="non-finite"):
        evaluate.regression_metrics([1.0, np.inf], [1.0, 2.0])


def test_regression_metrics_rejects_zero_mean_denominator():
    with pytest.raises(evaluate.MetricError, match="zero mean"):
        evaluate.regression_metrics([-1.0, 1.0], [-1.0, 1.0])


def test_gini_rejects_zero_total_revenue():
    with pytest.raises(evaluate.MetricError, match="zero"):
        evaluate.normalised_gini([0.0, 0.0], [1.0, 2.0])


def test_k2_rejects_too_few_residuals():
    with pytest.raises(evaluate.MetricError, match="at least 8"):
        evaluate.dagostino_k2([1.0, 2.0, 3.0])


def test_interval_rejects_invalid_level():
    with pytest.raises(evaluate.MetricError, match="between 0 and 1"):
        evaluate.empirical_interval([1.0, 2.0, 3.0], level=1.5)


def test_coverage_rejects_mismatched_lengths():
    with pytest.raises(evaluate.MetricError, match="equal length"):
        evaluate.interval_coverage([1.0, 2.0], [0.0], [3.0, 4.0])
