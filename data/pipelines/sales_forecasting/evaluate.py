"""Evaluation metrics, drift diagnostics and empirical forecast intervals.

Metric conventions are documented in ``docs/sales-forecasting/evaluation.md``.
The K2 metric is D'Agostino's K-squared residual-normality statistic, not a
prediction-accuracy score.
"""

from __future__ import annotations

import math
import warnings

import numpy as np
from scipy import stats

BUSINESS_LINE_MIX_UNAVAILABLE = "underlying business-line revenue mix not present in consolidated-only data"


class MetricError(ValueError):
    """Raised when metric inputs are invalid."""


def _as_float_array(values, name: str) -> np.ndarray:
    array = np.asarray(values, dtype=float).ravel()
    if array.size == 0:
        raise MetricError(f"{name} must not be empty")
    if not np.isfinite(array).all():
        raise MetricError(f"{name} contains non-finite values")
    return array


def regression_metrics(actual, predicted) -> dict:
    """Core accuracy metrics with explicit sign and normalisation conventions."""

    a = _as_float_array(actual, "actual")
    p = _as_float_array(predicted, "predicted")
    if a.shape != p.shape:
        raise MetricError(f"Length mismatch: actual={a.size}, predicted={p.size}")

    residuals = a - p
    mse = float(np.mean(residuals**2))
    rmse = float(math.sqrt(mse))
    mae = float(np.mean(np.abs(residuals)))
    mean_actual = float(np.mean(a))

    ss_res = float(np.sum(residuals**2))
    ss_tot = float(np.sum((a - mean_actual) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else float("nan")

    if mean_actual == 0:
        raise MetricError("Cannot normalise by zero mean actual revenue")

    return {
        "mse_usd2": mse,
        "rmse_usd": rmse,
        "mae_usd": mae,
        "r2": r2,
        "mean_signed_error_usd": float(np.mean(p - a)),
        "mean_actual_usd": mean_actual,
        "normalised_mse_pct": float(100.0 * mse / (mean_actual**2)),
        "rmse_pct_mean_revenue": float(100.0 * rmse / mean_actual),
        "normalised_mse_pct_label": "MSE as a percentage of squared mean revenue",
        "rmse_pct_mean_revenue_label": "RMSE as a percentage of average monthly revenue",
        "n_observations": int(a.size),
    }


def mean_signed_error(actual, predicted) -> float:
    """Positive values mean the forecast over-predicts revenue."""

    a = _as_float_array(actual, "actual")
    p = _as_float_array(predicted, "predicted")
    if a.shape != p.shape:
        raise MetricError("Length mismatch in signed error")
    return float(np.mean(p - a))


def population_stability_index(
    reference,
    current,
    *,
    bins: int = 10,
    epsilon: float = 1e-6,
) -> dict:
    """Revenue-distribution PSI using training-derived equal-width bins.

    Overflow tails are included (-inf, +inf) so held-out values above/below the
    training range are still counted. Proportions are smoothed and renormalised
    before taking logs, so an empty bin cannot produce an infinite result.
    """

    ref = _as_float_array(reference, "reference")
    cur = _as_float_array(current, "current")
    if bins < 1:
        raise MetricError("bins must be >= 1")

    if float(np.min(ref)) == float(np.max(ref)):
        edges = np.array([-np.inf, np.inf], dtype=float)
    else:
        inner = np.linspace(float(np.min(ref)), float(np.max(ref)), bins + 1)
        edges = inner.astype(float).copy()
        edges[0] = -np.inf
        edges[-1] = np.inf

    ref_counts, _ = np.histogram(ref, bins=edges)
    cur_counts, _ = np.histogram(cur, bins=edges)

    ref_prop = ref_counts.astype(float) / max(ref_counts.sum(), 1)
    cur_prop = cur_counts.astype(float) / max(cur_counts.sum(), 1)

    ref_prop = np.clip(ref_prop, epsilon, None)
    cur_prop = np.clip(cur_prop, epsilon, None)
    ref_prop = ref_prop / ref_prop.sum()
    cur_prop = cur_prop / cur_prop.sum()

    psi = float(np.sum((cur_prop - ref_prop) * np.log(cur_prop / ref_prop)))
    return {
        "psi": psi,
        "bins": int(len(edges) - 1),
        "bin_edges": [float(-np.inf) if np.isneginf(x) else float(np.inf) if np.isposinf(x) else float(x) for x in edges],
        "reference_proportions": [float(x) for x in ref_prop],
        "current_proportions": [float(x) for x in cur_prop],
    }


def normalised_gini(actual, predicted) -> float:
    """Regression-compatible Gini normalised by the perfect actual ranking.

    Observations are sorted ascending by predicted revenue (stable tie handling,
    original order preserved within ties), the cumulative actual revenue curve is
    measured, and the result is divided by the same statistic for a perfect
    ascending actual ranking. A random ordering is ~0; a perfect ordering is 1.
    """

    a = _as_float_array(actual, "actual")
    p = _as_float_array(predicted, "predicted")
    if a.shape != p.shape:
        raise MetricError("Length mismatch in Gini")
    total = float(np.sum(a))
    if total == 0:
        raise MetricError("Gini is undefined when total actual revenue is zero")

    n = a.size
    order = np.argsort(p, kind="mergesort")
    cum_model = np.cumsum(a[order])
    gini_model = float(cum_model.sum() / (n * total) - (n + 1) / (2 * n))

    cum_perfect = np.cumsum(np.sort(a, kind="mergesort"))
    gini_perfect = float(cum_perfect.sum() / (n * total) - (n + 1) / (2 * n))
    if gini_perfect == 0:
        raise MetricError("Gini is undefined when the perfect ranking has zero spread")
    return float(gini_model / gini_perfect)


def dagostino_k2(residuals) -> dict:
    """D'Agostino's K-squared test of residual normality (not accuracy)."""

    r = _as_float_array(residuals, "residuals")
    if r.size < 8:
        raise MetricError("D'Agostino K2 requires at least 8 residuals")

    if float(np.std(r)) == 0.0:
        return {
            "k2_statistic": float("nan"),
            "k2_p_value": float("nan"),
            "k2_definition": "D'Agostino K-squared residual normality",
            "k2_note": "All residuals are identical; normality test is undefined",
        }

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        statistic, p_value = stats.normaltest(r)
    return {
        "k2_statistic": float(statistic),
        "k2_p_value": float(p_value),
        "k2_definition": "D'Agostino K-squared residual normality",
        "k2_note": "Small decision variables; treat as a diagnostic, not proof of quality",
    }


def empirical_interval(residuals, *, level: float = 0.90) -> dict:
    """Pooled empirical residual quantiles used as an approximate band."""

    r = _as_float_array(residuals, "residuals")
    if not 0.0 < level < 1.0:
        raise MetricError("Interval level must be between 0 and 1")
    alpha = (1.0 - level) / 2.0
    lower, upper = np.quantile(r, [alpha, 1.0 - alpha])
    return {
        "level": float(level),
        "residual_lower_quantile": float(lower),
        "residual_upper_quantile": float(upper),
        "method": "pooled empirical residual quantiles from training-period backtests",
    }


def apply_interval(predicted, interval: dict, *, clip_lower_at_zero: bool = True):
    """Return lower/upper bounds of the point forecast band."""

    p = _as_float_array(predicted, "predicted")
    lower = p + float(interval["residual_lower_quantile"])
    upper = p + float(interval["residual_upper_quantile"])
    if clip_lower_at_zero:
        lower = np.clip(lower, 0.0, None)
    if (lower > upper).any():  # pragma: no cover - guard
        raise MetricError("Interval lower bound exceeds upper bound")
    return lower, upper


def interval_coverage(actual, lower, upper) -> dict:
    """Observed share of actuals inside the band, plus mean band width."""

    a = _as_float_array(actual, "actual")
    lo = _as_float_array(lower, "lower")
    hi = _as_float_array(upper, "upper")
    if not (a.shape == lo.shape == hi.shape):
        raise MetricError("Coverage inputs must have equal length")
    inside = (a >= lo) & (a <= hi)
    return {
        "coverage": float(np.mean(inside)),
        "mean_width_usd": float(np.mean(hi - lo)),
    }


def full_metric_report(
    actual,
    predicted,
    *,
    reference_revenue,
    interval: dict | None = None,
    clip_lower_at_zero: bool = True,
) -> dict:
    """Assemble the complete evaluation payload for ``metrics.json``."""

    core = regression_metrics(actual, predicted)
    residuals = _as_float_array(actual, "actual") - _as_float_array(predicted, "predicted")
    report: dict = {
        "accuracy": core,
        "psi_revenue": population_stability_index(reference_revenue, actual),
        "business_line_mix_psi": {
            "value": None,
            "available": False,
            "reason": BUSINESS_LINE_MIX_UNAVAILABLE,
        },
        "gini_normalised": normalised_gini(actual, predicted),
        "k2": dagostino_k2(residuals),
    }

    if interval is not None:
        lower, upper = apply_interval(predicted, interval, clip_lower_at_zero=clip_lower_at_zero)
        report["interval"] = {
            **interval,
            "clip_lower_at_zero": bool(clip_lower_at_zero),
            **interval_coverage(actual, lower, upper),
        }
    return report
