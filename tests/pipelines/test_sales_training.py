"""Tests for baselines, backtests, model selection and leakage safeguards."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting import prepare, train as sales_train
from data.pipelines.sales_forecasting.__main__ import PipelineError, build_forecast
from tests.pipelines._sales_helpers import make_raw_frame, make_series_frame


@pytest.fixture(autouse=True)
def fast_random_forest(monkeypatch):
    """Keep the test suite quick; production uses the full PARAM_CANDIDATES."""

    monkeypatch.setattr(
        sales_train,
        "PARAM_CANDIDATES",
        (
            {"n_estimators": 20, "max_depth": 4, "min_samples_leaf": 1, "max_features": 1.0},
            {"n_estimators": 20, "max_depth": 3, "min_samples_leaf": 2, "max_features": "sqrt"},
        ),
    )


@pytest.fixture
def train_frame():
    return make_series_frame("2016-01-01", 96)


@pytest.fixture
def split_frames():
    prepared = prepare.validate_sales_frame(make_raw_frame("2016-01-01", 120))
    return prepare.split_train_test(prepared.frame)


# --------------------------------------------------------------------------- #
# Happy paths
# --------------------------------------------------------------------------- #


def test_backtests_cover_two_expanding_folds(train_frame):
    result = sales_train.run_backtests(train_frame)
    assert len(result.folds) == 2
    assert all(fold["test_start"] <= fold["test_end"] for fold in result.folds)
    for name, payload in result.candidates.items():
        assert payload["mean_rmse_usd"] > 0
        assert len(payload["per_fold"]) == 2
        assert all(fold["n"] == 24 for fold in payload["per_fold"])
    assert set(result.baselines) == {"seasonal_naive", "trend_plus_seasonality"}
    assert result.selected.name in result.candidates
    assert result.calibration_residuals


def test_selected_configuration_is_the_lowest_validation_rmse(train_frame):
    result = sales_train.run_backtests(train_frame)
    best = min(result.candidates, key=lambda n: result.candidates[n]["mean_rmse_usd"])
    assert result.selected.name == best


def test_seasonal_naive_repeats_the_final_calendar_pattern(train_frame):
    forecast = sales_train.seasonal_naive_forecast(train_frame, 24)
    jan_2023 = float(train_frame.loc[pd.Timestamp("2023-01-01"), "revenue_usd"])
    dec_2023 = float(train_frame.loc[pd.Timestamp("2023-12-01"), "revenue_usd"])
    assert forecast.loc[pd.Timestamp("2024-01-01"), "prediction"] == pytest.approx(jan_2023)
    assert forecast.loc[pd.Timestamp("2024-12-01"), "prediction"] == pytest.approx(dec_2023)
    # Second forecast year reuses the same pattern, not actual 2024 values.
    assert forecast.loc[pd.Timestamp("2025-01-01"), "prediction"] == pytest.approx(jan_2023)


def test_trend_seasonal_baseline_produces_finite_ordered_forecast(train_frame):
    forecast = sales_train.trend_seasonal_forecast(train_frame, 24)
    assert len(forecast) == 24
    assert forecast.index.is_monotonic_increasing
    assert np.isfinite(forecast["prediction"].to_numpy()).all()


def test_random_forest_forecaster_fits_and_forecasts():
    frame = make_series_frame("2016-01-01", 60)
    model = sales_train.RandomForestForecaster(
        {"n_estimators": 20, "max_depth": 4, "min_samples_leaf": 1, "max_features": 1.0}
    ).fit(frame)
    forecast = model.forecast(frame, 24)
    assert len(forecast) == 24
    assert forecast.index[0] == frame.index[-1] + pd.DateOffset(months=1)
    assert np.isfinite(forecast["prediction"].to_numpy()).all()


def test_residual_trend_forecaster_fits_and_forecasts():
    frame = make_series_frame("2016-01-01", 60)
    model = sales_train.ResidualTrendForecaster(
        {"n_estimators": 20, "max_depth": 4, "min_samples_leaf": 1, "max_features": 1.0}
    ).fit(frame)
    forecast = model.forecast(frame, 24)
    assert len(forecast) == 24
    assert np.isfinite(forecast["prediction"].to_numpy()).all()


def test_random_forest_fitted_values_cover_the_usable_rows():
    frame = make_series_frame("2016-01-01", 60)
    model = sales_train.RandomForestForecaster(
        {"n_estimators": 20, "max_depth": 4, "min_samples_leaf": 1, "max_features": 1.0}
    ).fit(frame)
    fitted = model.fitted_values(frame)
    assert len(fitted) == 60 - 12
    assert fitted.index.equals(frame.index[12:])
    assert np.isfinite(fitted.to_numpy()).all()


def test_residual_trend_fitted_values_cover_the_usable_rows():
    frame = make_series_frame("2016-01-01", 60)
    model = sales_train.ResidualTrendForecaster(
        {"n_estimators": 20, "max_depth": 4, "min_samples_leaf": 1, "max_features": 1.0}
    ).fit(frame)
    fitted = model.fitted_values(frame)
    assert len(fitted) == 60 - 12
    assert fitted.index.equals(frame.index[12:])
    assert np.isfinite(fitted.to_numpy()).all()


# --------------------------------------------------------------------------- #
# Leakage tests
# --------------------------------------------------------------------------- #


def test_altering_test_targets_does_not_change_predictions_or_selection(split_frames):
    train, test = split_frames
    baseline = build_forecast(train, test)

    altered = test.copy()
    altered["revenue_usd"] = altered["revenue_usd"] * 5.0
    changed = build_forecast(train, altered)

    for column in ("predicted", "lower", "upper"):
        np.testing.assert_allclose(
            baseline["predictions"][column].to_numpy(),
            changed["predictions"][column].to_numpy(),
        )
    assert baseline["backtests"].selected.name == changed["backtests"].selected.name
    assert baseline["interval"] == changed["interval"]


def test_future_contract_columns_cannot_affect_forecasts(split_frames):
    train, test = split_frames
    baseline = build_forecast(train, test)

    mutated = test.copy()
    mutated["active_contracts"] = mutated["active_contracts"] * 10 + 999
    mutated["avg_contract_value_usd"] = mutated["avg_contract_value_usd"] * 3.0
    changed = build_forecast(train, mutated)

    np.testing.assert_allclose(
        baseline["predictions"]["predicted"].to_numpy(),
        changed["predictions"]["predicted"].to_numpy(),
    )


# --------------------------------------------------------------------------- #
# Failure cases
# --------------------------------------------------------------------------- #


def test_forecasting_before_fitting_is_rejected():
    model = sales_train.RandomForestForecaster({"n_estimators": 5})
    with pytest.raises(sales_train.TrainError, match="fitted"):
        model.forecast(make_series_frame(n=24), 3)


def test_fitted_values_before_fitting_is_rejected():
    model = sales_train.ResidualTrendForecaster({"n_estimators": 5})
    with pytest.raises(sales_train.TrainError, match="fitted"):
        model.fitted_values(make_series_frame(n=48))


def test_baselines_require_a_full_year_of_history():
    short = make_series_frame("2020-01-01", 11)
    with pytest.raises(sales_train.TrainError, match="at least 12"):
        sales_train.seasonal_naive_forecast(short, 3)


def test_backtests_require_at_least_one_fold(train_frame):
    with pytest.raises(sales_train.TrainError, match="fold"):
        sales_train.run_backtests(train_frame, folds=())


def test_forecast_horizon_must_match_test_length(split_frames):
    train, test = split_frames
    with pytest.raises(PipelineError, match="Horizon"):
        build_forecast(train, test, horizon=12)
