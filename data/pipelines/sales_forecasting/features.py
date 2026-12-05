"""Causal feature engineering for the Nexova revenue forecaster.

All revenue-derived features use only prior observations. The final two years
are never used to build training features, and the recursive forecast appends
*predictions* (never actual test revenue) to the history before generating the
next month's features.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

FEATURE_COLUMNS: tuple[str, ...] = (
    "month_of_year",
    "quarter",
    "elapsed_months",
    "month_sin",
    "month_cos",
    "revenue_lag_1",
    "revenue_lag_3",
    "revenue_lag_12",
    "revenue_roll_mean_3",
    "revenue_roll_mean_12",
)

MIN_HISTORY_MONTHS = 12


class FeatureError(ValueError):
    """Raised when features cannot be built from the available history."""


@dataclass(frozen=True)
class TrainingMatrix:
    """Feature matrix and aligned target for fitting."""

    X: pd.DataFrame
    y: pd.Series
    dates: pd.DatetimeIndex
    raw_count: int
    usable_count: int

    def as_meta(self) -> dict:
        return {
            "raw_training_months": self.raw_count,
            "usable_training_months": self.usable_count,
            "warmup_rows_dropped": self.raw_count - self.usable_count,
            "first_usable_month": str(self.dates.min().date()),
            "last_usable_month": str(self.dates.max().date()),
        }


def _elapsed_months(timestamp: pd.Timestamp, series_start: pd.Timestamp) -> int:
    return (timestamp.year - series_start.year) * 12 + (timestamp.month - series_start.month)


def _calendar_values(timestamp: pd.Timestamp, series_start: pd.Timestamp) -> dict[str, float]:
    month = timestamp.month
    angle = 2.0 * math.pi * (month - 1) / 12.0
    return {
        "month_of_year": float(month),
        "quarter": float(timestamp.quarter),
        "elapsed_months": float(_elapsed_months(timestamp, series_start)),
        "month_sin": math.sin(angle),
        "month_cos": math.cos(angle),
    }


def build_feature_frame(frame: pd.DataFrame, series_start: pd.Timestamp) -> pd.DataFrame:
    """Append calendar and causal revenue features to a monthly frame."""

    if "revenue_usd" not in frame.columns:
        raise FeatureError("Frame must contain a 'revenue_usd' column")
    if not isinstance(frame.index, pd.DatetimeIndex):
        raise FeatureError("Frame index must be a month-start DatetimeIndex")
    if frame.empty:
        raise FeatureError("Cannot build features from an empty frame")

    out = frame.copy()
    start = pd.Timestamp(series_start)

    calendar = pd.DataFrame(
        [_calendar_values(ts, start) for ts in out.index],
        index=out.index,
    )
    out = out.join(calendar)

    revenue = out["revenue_usd"]
    out["revenue_lag_1"] = revenue.shift(1)
    out["revenue_lag_3"] = revenue.shift(3)
    out["revenue_lag_12"] = revenue.shift(12)
    out["revenue_roll_mean_3"] = revenue.shift(1).rolling(3).mean()
    out["revenue_roll_mean_12"] = revenue.shift(1).rolling(12).mean()
    return out


def training_matrix(
    frame: pd.DataFrame,
    series_start: pd.Timestamp,
    *,
    feature_columns: tuple[str, ...] = FEATURE_COLUMNS,
) -> TrainingMatrix:
    """Build the fit-ready matrix, dropping only lag warm-up rows."""

    featured = build_feature_frame(frame, series_start)
    usable = featured.dropna(subset=list(feature_columns))
    if usable.empty:
        raise FeatureError(
            "No usable training rows after lag warm-up; need at least "
            f"{MIN_HISTORY_MONTHS} prior months"
        )

    X = usable.loc[:, list(feature_columns)].astype(float)
    y = usable["revenue_usd"].astype(float)
    return TrainingMatrix(
        X=X,
        y=y,
        dates=usable.index,
        raw_count=len(frame),
        usable_count=len(usable),
    )


def build_recursive_feature_row(
    history: pd.Series,
    target_date: pd.Timestamp,
    series_start: pd.Timestamp,
    *,
    feature_columns: tuple[str, ...] = FEATURE_COLUMNS,
) -> pd.Series:
    """Build one feature row for a future month from prior history only."""

    if len(history) < MIN_HISTORY_MONTHS:
        raise FeatureError(
            f"Need at least {MIN_HISTORY_MONTHS} prior months to build recursive "
            f"features; received {len(history)}"
        )

    values = dict(_calendar_values(pd.Timestamp(target_date), pd.Timestamp(series_start)))
    values["revenue_lag_1"] = float(history.iloc[-1])
    values["revenue_lag_3"] = float(history.iloc[-3])
    values["revenue_lag_12"] = float(history.iloc[-12])
    values["revenue_roll_mean_3"] = float(history.iloc[-3:].mean())
    values["revenue_roll_mean_12"] = float(history.iloc[-12:].mean())

    missing = [c for c in feature_columns if c not in values]
    if missing:  # pragma: no cover - guarded by FEATURE_COLUMNS
        raise FeatureError(f"Unsupported feature columns: {missing}")
    return pd.Series({c: values[c] for c in feature_columns}, dtype=float)


def recursive_forecast(
    model,
    history: pd.Series,
    horizon: int,
    series_start: pd.Timestamp,
    *,
    feature_columns: tuple[str, ...] = FEATURE_COLUMNS,
) -> pd.DataFrame:
    """Forecast ``horizon`` months, feeding predictions back into the history.

    ``history`` must be a revenue Series indexed by month-end-start dates in
    ascending order. Returns a frame indexed by the forecast months with a
    ``prediction`` column.
    """

    if horizon <= 0:
        raise FeatureError("Forecast horizon must be a positive integer")
    if not isinstance(history.index, pd.DatetimeIndex) or history.empty:
        raise FeatureError("History must be a non-empty month-start Series")
    if len(history) < MIN_HISTORY_MONTHS:
        raise FeatureError(
            f"Need at least {MIN_HISTORY_MONTHS} history months; received {len(history)}"
        )

    working = history.astype(float).sort_index().copy()
    predictions: list[float] = []
    dates: list[pd.Timestamp] = []
    last_date = working.index[-1]

    for step in range(1, horizon + 1):
        target = last_date + pd.DateOffset(months=step)
        row = build_recursive_feature_row(
            working,
            target,
            series_start,
            feature_columns=feature_columns,
        )
        prediction = float(model.predict(row.to_frame().T)[0])
        working.loc[target] = prediction
        predictions.append(prediction)
        dates.append(target)

    return pd.DataFrame(
        {"prediction": predictions},
        index=pd.DatetimeIndex(dates, name="month"),
    )


def seasonal_profile(frame: pd.DataFrame) -> dict[str, object]:
    """Training-only description of growth and seasonality for reporting."""

    revenue = frame["revenue_usd"].astype(float)
    overall_mean = float(revenue.mean())
    monthly_index = {
        int(month): float(revenue[revenue.index.month == month].mean() / overall_mean)
        for month in range(1, 13)
        if (revenue.index.month == month).any()
    }
    yearly = revenue.groupby(revenue.index.year).mean()
    yearly_growth_pct = {
        int(year): float((yearly.loc[year] / yearly.loc[year - 1] - 1.0) * 100.0)
        for year in yearly.index[1:]
    }
    return {
        "mean_monthly_revenue": overall_mean,
        "monthly_seasonal_index": monthly_index,
        "yearly_mean_growth_pct": yearly_growth_pct,
    }
