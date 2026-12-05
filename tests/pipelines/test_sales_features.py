"""Tests for calendar features, causal lags and recursive feature generation."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting import features
from tests.pipelines._sales_helpers import make_series, make_series_frame, monthly_index


class LagGrowthModel:
    """Predicts the previous month's revenue grown by 10% (proves recursion)."""

    def predict(self, X):
        return np.asarray(X["revenue_lag_1"], dtype=float) * 1.10


def _linear_frame(n: int = 24) -> pd.DataFrame:
    index = monthly_index(n=n)
    revenue = pd.Series(np.arange(1, n + 1, dtype=float), index=index)
    return pd.DataFrame({"revenue_usd": revenue})


# --------------------------------------------------------------------------- #
# Happy paths
# --------------------------------------------------------------------------- #


def test_lag_and_rolling_features_use_only_prior_months():
    frame = _linear_frame(24)
    featured = features.build_feature_frame(frame, frame.index.min())
    position = 12  # 13th month
    row = featured.iloc[position]
    values = frame["revenue_usd"].to_numpy()

    assert row["revenue_lag_1"] == values[position - 1]
    assert row["revenue_lag_3"] == values[position - 3]
    assert row["revenue_lag_12"] == values[position - 12]
    assert row["revenue_roll_mean_3"] == pytest.approx(values[position - 3 : position].mean())
    assert row["revenue_roll_mean_12"] == pytest.approx(values[position - 12 : position].mean())
    assert row["month_of_year"] == float(frame.index[position].month)


def test_training_matrix_drops_exactly_the_lag_warmup():
    frame = _linear_frame(24)
    matrix = features.training_matrix(frame, frame.index.min())
    assert matrix.raw_count == 24
    assert matrix.usable_count == 12
    assert list(matrix.X.columns) == list(features.FEATURE_COLUMNS)
    assert matrix.dates.min() == frame.index[12]
    assert matrix.dates.max() == frame.index[-1]


def test_recursive_forecast_feeds_predictions_back_into_features():
    history = make_series("2016-01-01", 12, base=100.0, annual_growth=0.0, seasonal=False)
    forecast = features.recursive_forecast(
        LagGrowthModel(), history, horizon=3, series_start=history.index.min()
    )
    expected_first = history.iloc[-1] * 1.10
    expected_second = expected_first * 1.10
    expected_third = expected_second * 1.10
    assert forecast["prediction"].iloc[0] == pytest.approx(expected_first)
    assert forecast["prediction"].iloc[1] == pytest.approx(expected_second)
    assert forecast["prediction"].iloc[2] == pytest.approx(expected_third)
    assert list(forecast.index) == list(
        pd.date_range("2017-01-01", periods=3, freq="MS")
    )


def test_recursive_feature_row_values():
    history = make_series("2016-01-01", 12, base=10.0, annual_growth=0.0, seasonal=False)
    target = pd.Timestamp("2017-01-01")
    row = features.build_recursive_feature_row(history, target, history.index.min())
    assert row["revenue_lag_1"] == pytest.approx(history.iloc[-1])
    assert row["revenue_lag_3"] == pytest.approx(history.iloc[-3])
    assert row["revenue_lag_12"] == pytest.approx(history.iloc[0])
    assert row["revenue_roll_mean_3"] == pytest.approx(history.iloc[-3:].mean())
    assert row["revenue_roll_mean_12"] == pytest.approx(history.mean())
    assert row["month_of_year"] == 1.0


def test_seasonal_profile_detects_august_low_and_january_high():
    profile = features.seasonal_profile(make_series_frame(n=120))
    assert profile["monthly_seasonal_index"][8] < 0.95
    assert profile["monthly_seasonal_index"][1] > 1.0
    assert profile["mean_monthly_revenue"] > 0


# --------------------------------------------------------------------------- #
# Edge cases
# --------------------------------------------------------------------------- #


def test_shortest_viable_history_produces_one_training_row():
    frame = _linear_frame(13)
    matrix = features.training_matrix(frame, frame.index.min())
    assert matrix.usable_count == 1


def test_rolling_means_are_nan_before_enough_history():
    frame = _linear_frame(24)
    featured = features.build_feature_frame(frame, frame.index.min())
    assert pd.isna(featured["revenue_lag_12"].iloc[11])
    assert not pd.isna(featured["revenue_lag_12"].iloc[12])


# --------------------------------------------------------------------------- #
# Failure cases
# --------------------------------------------------------------------------- #


def test_empty_frame_cannot_build_features():
    empty = pd.DataFrame({"revenue_usd": pd.Series(dtype=float)}, index=pd.DatetimeIndex([]))
    with pytest.raises(features.FeatureError, match="empty"):
        features.build_feature_frame(empty, pd.Timestamp("2016-01-01"))


def test_non_datetime_index_is_rejected():
    frame = pd.DataFrame({"revenue_usd": [1.0, 2.0]})
    with pytest.raises(features.FeatureError, match="DatetimeIndex"):
        features.build_feature_frame(frame, pd.Timestamp("2016-01-01"))


def test_missing_revenue_column_is_rejected():
    frame = _linear_frame(12).drop(columns=["revenue_usd"])
    with pytest.raises(features.FeatureError, match="revenue_usd"):
        features.build_feature_frame(frame, frame.index.min())


def test_recursive_row_requires_twelve_months():
    history = make_series("2016-01-01", 11)
    with pytest.raises(features.FeatureError, match="at least 12"):
        features.build_recursive_feature_row(
            history, pd.Timestamp("2016-12-01"), history.index.min()
        )


def test_recursive_forecast_rejects_bad_horizon():
    history = make_series("2016-01-01", 12)
    with pytest.raises(features.FeatureError, match="positive"):
        features.recursive_forecast(LagGrowthModel(), history, 0, history.index.min())


def test_recursive_forecast_rejects_short_history():
    history = make_series("2016-01-01", 6)
    with pytest.raises(features.FeatureError, match="at least 12"):
        features.recursive_forecast(LagGrowthModel(), history, 3, history.index.min())
