"""Model candidates, baselines, temporal backtests and configuration selection.

Random Forest is the selected regression algorithm. Because trees do not
extrapolate trends well, a documented ``trend + Random Forest residual``
candidate is evaluated alongside the plain Random Forest configurations and
selected only if it wins on training-period validation RMSE.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression

from .evaluate import empirical_interval, regression_metrics
from .features import (
    FEATURE_COLUMNS,
    build_feature_frame,
    build_recursive_feature_row,
    recursive_forecast,
    training_matrix,
)

RANDOM_STATE = 42
INTERVAL_LEVEL = 0.90
HORIZON = 24


class TrainError(RuntimeError):
    """Raised when training, backtesting or selection cannot proceed."""


PARAM_CANDIDATES: tuple[dict, ...] = (
    {"n_estimators": 200, "max_depth": None, "min_samples_leaf": 1, "max_features": 1.0},
    {"n_estimators": 300, "max_depth": 8, "min_samples_leaf": 1, "max_features": 0.8},
    {"n_estimators": 300, "max_depth": 6, "min_samples_leaf": 2, "max_features": "sqrt"},
    {"n_estimators": 400, "max_depth": 10, "min_samples_leaf": 1, "max_features": 0.6},
)


@dataclass(frozen=True)
class BacktestFold:
    name: str
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp


DEFAULT_FOLDS: tuple[BacktestFold, ...] = (
    BacktestFold(
        name="train_2016_2019_forecast_2020_2021",
        train_end=pd.Timestamp("2019-12-01"),
        test_start=pd.Timestamp("2020-01-01"),
        test_end=pd.Timestamp("2021-12-01"),
    ),
    BacktestFold(
        name="train_2016_2021_forecast_2022_2023",
        train_end=pd.Timestamp("2021-12-01"),
        test_start=pd.Timestamp("2022-01-01"),
        test_end=pd.Timestamp("2023-12-01"),
    ),
)


def _future_index(origin: pd.Timestamp, horizon: int) -> pd.DatetimeIndex:
    if horizon <= 0:
        raise TrainError("Horizon must be positive")
    return pd.date_range(
        start=pd.Timestamp(origin) + pd.DateOffset(months=1),
        periods=horizon,
        freq="MS",
        name="month",
    )


class RandomForestForecaster:
    kind = "random_forest"

    def __init__(self, params: dict) -> None:
        self.params = dict(params)
        self.model: RandomForestRegressor | None = None
        self.series_start: pd.Timestamp | None = None
        self.usable_info: dict = {}

    def fit(self, train_frame: pd.DataFrame) -> "RandomForestForecaster":
        self.series_start = pd.Timestamp(train_frame.index.min())
        matrix = training_matrix(train_frame, self.series_start)
        self.usable_info = matrix.as_meta()
        self.model = RandomForestRegressor(
            random_state=RANDOM_STATE, n_jobs=-1, **self.params
        )
        self.model.fit(matrix.X, matrix.y)
        return self

    def forecast(self, history_frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
        if self.model is None or self.series_start is None:
            raise TrainError("Random Forest forecaster must be fitted before forecasting")
        return recursive_forecast(
            self.model,
            history_frame["revenue_usd"],
            horizon,
            self.series_start,
        )

    def fitted_values(self, frame: pd.DataFrame) -> pd.Series:
        """In-sample fitted revenue on the usable (post-warm-up) rows."""

        if self.model is None or self.series_start is None:
            raise TrainError(
                "Random Forest forecaster must be fitted before producing fitted values"
            )
        matrix = training_matrix(frame, self.series_start)
        predictions = self.model.predict(matrix.X)
        return pd.Series(predictions, index=matrix.dates, name="revenue_usd")


def _trend_design(index: pd.DatetimeIndex, series_start: pd.Timestamp) -> pd.DataFrame:
    index = pd.DatetimeIndex(index)
    design = pd.DataFrame(index=index)
    design["elapsed_months"] = [
        (ts.year - series_start.year) * 12 + (ts.month - series_start.month) for ts in index
    ]
    for month in range(1, 12):
        design[f"month_{month}"] = (index.month == month).astype(float)
    return design.astype(float)


class ResidualTrendForecaster:
    kind = "trend_plus_rf_residual"

    def __init__(self, params: dict) -> None:
        self.params = dict(params)
        self.trend: LinearRegression | None = None
        self.residual_model: RandomForestRegressor | None = None
        self.series_start: pd.Timestamp | None = None
        self.usable_info: dict = {}

    def fit(self, train_frame: pd.DataFrame) -> "ResidualTrendForecaster":
        self.series_start = pd.Timestamp(train_frame.index.min())
        revenue = train_frame["revenue_usd"].astype(float)

        design = _trend_design(train_frame.index, self.series_start)
        self.trend = LinearRegression().fit(design, revenue)
        trend_fit = pd.Series(self.trend.predict(design), index=train_frame.index)
        residuals = revenue - trend_fit

        featured = build_feature_frame(train_frame, self.series_start).dropna(
            subset=list(FEATURE_COLUMNS)
        )
        X = featured.loc[:, list(FEATURE_COLUMNS)].astype(float)
        y = residuals.loc[featured.index].astype(float)
        self.usable_info = {
            "raw_training_months": len(train_frame),
            "usable_training_months": int(len(X)),
            "warmup_rows_dropped": len(train_frame) - int(len(X)),
        }
        self.residual_model = RandomForestRegressor(
            random_state=RANDOM_STATE, n_jobs=-1, **self.params
        )
        self.residual_model.fit(X, y)
        return self

    def forecast(self, history_frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
        if self.residual_model is None or self.trend is None or self.series_start is None:
            raise TrainError("Residual-trend forecaster must be fitted before forecasting")

        working = history_frame["revenue_usd"].astype(float).sort_index().copy()
        last_date = working.index[-1]
        dates: list[pd.Timestamp] = []
        predictions: list[float] = []

        for step in range(1, horizon + 1):
            target = last_date + pd.DateOffset(months=step)
            trend_design = _trend_design(pd.DatetimeIndex([target]), self.series_start)
            trend_pred = float(self.trend.predict(trend_design)[0])

            feature_row = build_recursive_feature_row(
                working, target, self.series_start
            )
            residual_pred = float(
                self.residual_model.predict(feature_row.to_frame().T)[0]
            )
            final = trend_pred + residual_pred
            working.loc[target] = final
            dates.append(target)
            predictions.append(final)

        return pd.DataFrame(
            {"prediction": predictions},
            index=pd.DatetimeIndex(dates, name="month"),
        )

    def fitted_values(self, frame: pd.DataFrame) -> pd.Series:
        """In-sample fitted revenue on the usable (post-warm-up) rows."""

        if self.residual_model is None or self.trend is None or self.series_start is None:
            raise TrainError(
                "Residual-trend forecaster must be fitted before producing fitted values"
            )
        featured = build_feature_frame(frame, self.series_start).dropna(
            subset=list(FEATURE_COLUMNS)
        )
        X = featured.loc[:, list(FEATURE_COLUMNS)].astype(float)
        design = _trend_design(featured.index, self.series_start)
        trend_fit = self.trend.predict(design)
        residual_fit = self.residual_model.predict(X)
        return pd.Series(
            trend_fit + residual_fit, index=featured.index, name="revenue_usd"
        )


def seasonal_naive_forecast(train_frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Repeat the final observed 12-month calendar pattern over the horizon."""

    if len(train_frame) < 12:
        raise TrainError("Seasonal naive baseline needs at least 12 training months")
    tail = train_frame["revenue_usd"].iloc[-12:]
    by_month = {
        int(ts.month): float(value) for ts, value in zip(tail.index, tail.to_numpy())
    }
    if len(by_month) < 12:
        raise TrainError("Seasonal naive baseline needs one observation per calendar month")

    dates = _future_index(train_frame.index[-1], horizon)
    predictions = [by_month[int(ts.month)] for ts in dates]
    return pd.DataFrame({"prediction": predictions}, index=dates)


def trend_seasonal_forecast(train_frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Linear time trend plus month dummies, fitted on the fold training data only."""

    series_start = pd.Timestamp(train_frame.index.min())
    design = _trend_design(train_frame.index, series_start)
    model = LinearRegression().fit(design, train_frame["revenue_usd"].astype(float))

    dates = _future_index(train_frame.index[-1], horizon)
    future_design = _trend_design(dates, series_start)
    return pd.DataFrame({"prediction": model.predict(future_design)}, index=dates)


@dataclass
class CandidateSpec:
    name: str
    kind: str
    params: dict
    factory: Callable[[], object] = field(repr=False)


@dataclass
class BacktestResult:
    folds: list[dict]
    candidates: dict[str, dict]
    baselines: dict[str, dict]
    selected: CandidateSpec
    calibration_residuals: list[float]

    def as_dict(self) -> dict:
        return {
            "folds": self.folds,
            "candidates": self.candidates,
            "baselines": self.baselines,
            "selected": {
                "name": self.selected.name,
                "kind": self.selected.kind,
                "params": self.selected.params,
                "mean_rmse_usd": self.candidates[self.selected.name]["mean_rmse_usd"],
            },
            "interval": empirical_interval(
                self.calibration_residuals, level=INTERVAL_LEVEL
            ),
        }


def _candidate_specs() -> list[CandidateSpec]:
    specs: list[CandidateSpec] = []
    for index, params in enumerate(PARAM_CANDIDATES):
        specs.append(
            CandidateSpec(
                name=f"random_forest_{index}",
                kind="random_forest",
                params=dict(params),
                factory=(lambda p=params: RandomForestForecaster(p)),
            )
        )
    specs.append(
        CandidateSpec(
            name="trend_plus_rf_residual",
            kind="trend_plus_rf_residual",
            params=dict(PARAM_CANDIDATES[0]),
            factory=(lambda p=PARAM_CANDIDATES[0]: ResidualTrendForecaster(p)),
        )
    )
    return specs


def _evaluate_candidate(
    spec: CandidateSpec,
    train_frame: pd.DataFrame,
    folds: tuple[BacktestFold, ...],
) -> dict:
    per_fold: list[dict] = []
    for fold in folds:
        sub_train = train_frame.loc[train_frame.index <= fold.train_end]
        actual_frame = train_frame.loc[
            (train_frame.index >= fold.test_start) & (train_frame.index <= fold.test_end)
        ]
        if actual_frame.empty:
            raise TrainError(f"Fold {fold.name} has no actuals in the training period")

        forecaster = spec.factory()
        forecaster.fit(sub_train)  # type: ignore[attr-defined]
        forecast = forecaster.forecast(sub_train, len(actual_frame))  # type: ignore[attr-defined]
        predicted = forecast["prediction"].reindex(actual_frame.index)
        if predicted.isna().any():
            raise TrainError(f"Fold {fold.name} produced missing predictions")

        metrics = regression_metrics(actual_frame["revenue_usd"], predicted)
        per_fold.append(
            {
                "fold": fold.name,
                "train_end": str(fold.train_end.date()),
                "test_start": str(fold.test_start.date()),
                "test_end": str(fold.test_end.date()),
                "n": int(len(actual_frame)),
                "rmse_usd": metrics["rmse_usd"],
                "mae_usd": metrics["mae_usd"],
                "mean_signed_error_usd": metrics["mean_signed_error_usd"],
                "actual": [float(x) for x in actual_frame["revenue_usd"].to_numpy()],
                "predicted": [float(x) for x in predicted.to_numpy()],
            }
        )

    return {
        "per_fold": per_fold,
        "mean_rmse_usd": float(np.mean([f["rmse_usd"] for f in per_fold])),
        "mean_mae_usd": float(np.mean([f["mae_usd"] for f in per_fold])),
        "mean_signed_error_usd": float(
            np.mean([f["mean_signed_error_usd"] for f in per_fold])
        ),
    }


def _evaluate_baseline(
    name: str,
    forecast_fn: Callable[[pd.DataFrame, int], pd.DataFrame],
    train_frame: pd.DataFrame,
    folds: tuple[BacktestFold, ...],
) -> dict:
    per_fold: list[dict] = []
    for fold in folds:
        sub_train = train_frame.loc[train_frame.index <= fold.train_end]
        actual_frame = train_frame.loc[
            (train_frame.index >= fold.test_start) & (train_frame.index <= fold.test_end)
        ]
        forecast = forecast_fn(sub_train, len(actual_frame))
        predicted = forecast["prediction"].reindex(actual_frame.index)
        metrics = regression_metrics(actual_frame["revenue_usd"], predicted)
        per_fold.append(
            {
                "fold": fold.name,
                "rmse_usd": metrics["rmse_usd"],
                "mae_usd": metrics["mae_usd"],
                "mean_signed_error_usd": metrics["mean_signed_error_usd"],
            }
        )
    return {
        "name": name,
        "per_fold": per_fold,
        "mean_rmse_usd": float(np.mean([f["rmse_usd"] for f in per_fold])),
        "mean_mae_usd": float(np.mean([f["mae_usd"] for f in per_fold])),
        "mean_signed_error_usd": float(
            np.mean([f["mean_signed_error_usd"] for f in per_fold])
        ),
    }


def run_backtests(
    train_frame: pd.DataFrame,
    folds: tuple[BacktestFold, ...] = DEFAULT_FOLDS,
) -> BacktestResult:
    """Score every candidate and baseline on expanding-window 24-month folds."""

    if len(folds) == 0:
        raise TrainError("At least one backtest fold is required")

    fold_payload = [
        {
            "name": fold.name,
            "train_end": str(fold.train_end.date()),
            "test_start": str(fold.test_start.date()),
            "test_end": str(fold.test_end.date()),
        }
        for fold in folds
    ]

    candidates: dict[str, dict] = {}
    for spec in _candidate_specs():
        candidates[spec.name] = _evaluate_candidate(spec, train_frame, folds)

    baselines = {
        "seasonal_naive": _evaluate_baseline(
            "seasonal_naive", seasonal_naive_forecast, train_frame, folds
        ),
        "trend_plus_seasonality": _evaluate_baseline(
            "trend_plus_seasonality", trend_seasonal_forecast, train_frame, folds
        ),
    }

    best_name = min(candidates, key=lambda name: candidates[name]["mean_rmse_usd"])
    selected = next(spec for spec in _candidate_specs() if spec.name == best_name)

    residuals: list[float] = []
    for fold in candidates[best_name]["per_fold"]:
        for actual, predicted in zip(fold["actual"], fold["predicted"]):
            residuals.append(float(predicted) - float(actual))
    if not residuals:
        raise TrainError("No calibration residuals were produced")

    return BacktestResult(
        folds=fold_payload,
        candidates=candidates,
        baselines=baselines,
        selected=selected,
        calibration_residuals=residuals,
    )


def fit_final(spec: CandidateSpec, train_frame: pd.DataFrame):
    """Fit the selected configuration on the full eligible training history."""

    forecaster = spec.factory()
    forecaster.fit(train_frame)  # type: ignore[attr-defined]
    return forecaster
