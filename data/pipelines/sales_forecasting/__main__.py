"""End-to-end orchestration for the Nexova sales forecast.

Separates deterministic forecasting (train history only, recursive predictions)
from scoring (which may read test actuals). ``build_forecast`` never receives
test target values, which is what the leakage tests assert.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

from . import prepare
from .evaluate import apply_interval, empirical_interval, full_metric_report, regression_metrics
from .features import FEATURE_COLUMNS, seasonal_profile, training_matrix
from .train import HORIZON, INTERVAL_LEVEL, RANDOM_STATE, BacktestResult
from .visualize import plot_forecast

__all__ = [
    "build_forecast",
    "score_forecast",
    "forecast_and_score",
    "run_pipeline",
    "main",
]


class PipelineError(RuntimeError):
    """Raised when the end-to-end pipeline cannot complete."""


def _json_safe(value):
    """Recursively make a payload strictly JSON-serialisable."""

    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if isinstance(value, (pd.Timestamp,)):
        return value.strftime("%Y-%m-%d")
    return value


def build_forecast(
    train_frame: pd.DataFrame,
    test_frame: pd.DataFrame,
    *,
    horizon: int = HORIZON,
):
    """Fit on train history and produce the recursive test-period forecast.

    Uses only ``train_frame`` revenue and recursively appended predictions.
    """

    if horizon != len(test_frame):
        raise PipelineError(
            f"Horizon {horizon} does not match test length {len(test_frame)}"
        )
    from .train import fit_final, run_backtests

    backtests: BacktestResult = run_backtests(train_frame)
    final_model = fit_final(backtests.selected, train_frame)
    forecast = final_model.forecast(train_frame, horizon).reindex(test_frame.index)
    if forecast["prediction"].isna().any():
        raise PipelineError("Recursive forecast did not cover every test month")

    interval = empirical_interval(backtests.calibration_residuals, level=INTERVAL_LEVEL)
    predicted = forecast["prediction"].to_numpy(dtype=float)
    lower, upper = apply_interval(predicted, interval, clip_lower_at_zero=True)

    predictions = pd.DataFrame(
        {
            "actual": test_frame["revenue_usd"].to_numpy(dtype=float),
            "predicted": predicted,
            "lower": lower,
            "upper": upper,
        },
        index=pd.DatetimeIndex(test_frame.index, name="month"),
    )
    return {
        "predictions": predictions,
        "interval": interval,
        "backtests": backtests,
        "model": final_model,
    }


def _baseline_test_metrics(
    train_frame: pd.DataFrame, test_frame: pd.DataFrame
) -> dict:
    from .train import seasonal_naive_forecast, trend_seasonal_forecast

    baselines = {
        "seasonal_naive": seasonal_naive_forecast,
        "trend_plus_seasonality": trend_seasonal_forecast,
    }
    results: dict[str, dict] = {}
    for name, forecast_fn in baselines.items():
        forecast = forecast_fn(train_frame, len(test_frame))
        predicted = forecast["prediction"].reindex(test_frame.index)
        results[name] = regression_metrics(test_frame["revenue_usd"], predicted)
    return results


def score_forecast(
    train_frame: pd.DataFrame,
    test_frame: pd.DataFrame,
    predictions: pd.DataFrame,
    interval: dict,
) -> dict:
    """Score a deterministic forecast against the held-out actuals."""

    report = full_metric_report(
        test_frame["revenue_usd"],
        predictions["predicted"],
        reference_revenue=train_frame["revenue_usd"],
        interval=interval,
        clip_lower_at_zero=True,
    )

    per_year: dict[str, dict] = {}
    for year in sorted(set(predictions.index.year)):
        mask = predictions.index.year == year
        per_year[str(int(year))] = regression_metrics(
            predictions.loc[mask, "actual"], predictions.loc[mask, "predicted"]
        )
    report["per_year"] = per_year
    report["baselines_test"] = _baseline_test_metrics(train_frame, test_frame)
    return report


def forecast_and_score(
    train_frame: pd.DataFrame,
    test_frame: pd.DataFrame,
    *,
    horizon: int = HORIZON,
) -> dict:
    """Convenience wrapper used by tests and the CLI."""

    built = build_forecast(train_frame, test_frame, horizon=horizon)
    metrics = score_forecast(
        train_frame, test_frame, built["predictions"], built["interval"]
    )
    return {**built, "metrics": metrics}


def _write_artifacts(
    output_dir: Path,
    *,
    prepared: prepare.PreparedSalesData,
    train_frame: pd.DataFrame,
    test_frame: pd.DataFrame,
    result: dict,
    feature_meta: dict,
    seasonal: dict,
    plot: bool,
    title: str,
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    predictions: pd.DataFrame = result["predictions"]
    backtests: BacktestResult = result["backtests"]

    csv_frame = predictions.rename(
        columns={
            "actual": "actual_revenue_usd",
            "predicted": "predicted_revenue_usd",
            "lower": "lower_bound_usd",
            "upper": "upper_bound_usd",
        }
    )
    predictions_path = output_dir / "predictions.csv"
    csv_frame.to_csv(predictions_path, index_label="month", date_format="%Y-%m-%d")

    metric_payload = {
        "dataset": prepared.report.as_dict(),
        "split": {
            "train_start": str(train_frame.index.min().date()),
            "train_end": str(train_frame.index.max().date()),
            "test_start": str(test_frame.index.min().date()),
            "test_end": str(test_frame.index.max().date()),
            "raw_train_months": int(len(train_frame)),
            "raw_test_months": int(len(test_frame)),
        },
        "features": list(FEATURE_COLUMNS),
        "feature_availability": (
            "calendar features and lag/rolling revenue only; active_contracts and "
            "avg_contract_value_usd excluded because they are not known in advance"
        ),
        "training": feature_meta,
        "model": {
            "selected": backtests.selected.name,
            "kind": backtests.selected.kind,
            "params": backtests.selected.params,
            "random_state": RANDOM_STATE,
        },
        "backtests": backtests.as_dict(),
        "evaluation": result["metrics"],
        "seasonal_profile": seasonal,
        "limitations": {
            "business_line_mix_psi": (
                "Unavailable: consolidated-only history cannot reveal the "
                "headhunting/outsourcing/training revenue mix drift."
            ),
            "k2": (
                "D'Agostino's K-squared is a residual-normality diagnostic, not a "
                "prediction-accuracy score."
            ),
            "interval": (
                "Approximate pooled empirical band calibrated on training-period "
                "backtests; not a guaranteed-coverage prediction interval."
            ),
            "trend_extrapolation": (
                "Trees do not extrapolate the 1%/7% growth trend; a trend + residual "
                "candidate was evaluated to mitigate systematic underprediction."
            ),
        },
        "versions": {
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "scikit_learn": sklearn.__version__,
        },
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    metrics_path = output_dir / "metrics.json"
    with open(metrics_path, "w", encoding="utf-8") as handle:
        json.dump(_json_safe(metric_payload), handle, indent=2)

    model_path = output_dir / "model.joblib"
    joblib.dump(result["model"], model_path)

    paths = {
        "metrics": metrics_path,
        "predictions": predictions_path,
        "model": model_path,
    }
    if plot:
        plot_path = plot_forecast(
            predictions,
            output_dir / "forecast_vs_actual.png",
            title=title,
            interval_level=INTERVAL_LEVEL,
        )
        paths["plot"] = plot_path
    return paths


def run_pipeline(
    data_path: str | Path,
    output_dir: str | Path = "artifacts/sales-forecasting",
    *,
    horizon: int = HORIZON,
    plot: bool = True,
    title: str = "Nexova consolidated monthly revenue: 2024-2025 forecast vs actual",
) -> dict:
    """Load, validate, split, backtest, fit, forecast, score and export."""

    prepared = prepare.load_sales_csv(
        data_path,
        expected_start=prepare.TRAIN_START,
        expected_end=prepare.TEST_END,
    )
    frame = prepared.frame
    train_frame, test_frame = prepare.split_train_test(frame)

    if len(train_frame) != prepare.EXPECTED_RAW_TRAIN_MONTHS:
        raise PipelineError(
            f"Expected {prepare.EXPECTED_RAW_TRAIN_MONTHS} training months, got {len(train_frame)}"
        )
    if len(test_frame) != prepare.EXPECTED_RAW_TEST_MONTHS:
        raise PipelineError(
            f"Expected {prepare.EXPECTED_RAW_TEST_MONTHS} test months, got {len(test_frame)}"
        )

    feature_meta = training_matrix(train_frame, train_frame.index.min()).as_meta()
    seasonal = seasonal_profile(train_frame)
    result = forecast_and_score(train_frame, test_frame, horizon=horizon)

    output_path = Path(output_dir)
    try:
        paths = _write_artifacts(
            output_path,
            prepared=prepared,
            train_frame=train_frame,
            test_frame=test_frame,
            result=result,
            feature_meta=feature_meta,
            seasonal=seasonal,
            plot=plot,
            title=title,
        )
    except OSError as exc:
        raise PipelineError(f"Could not write artifacts to {output_path}: {exc}") from exc

    return {"prepared": prepared, "result": result, "paths": paths, "seasonal": seasonal}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Train and evaluate the Nexova monthly sales forecast."
    )
    parser.add_argument(
        "--data",
        default="data/raw/nexova_sales.csv",
        help="Path to the raw sales CSV (default: data/raw/nexova_sales.csv)",
    )
    parser.add_argument(
        "--output",
        default="artifacts/sales-forecasting",
        help="Artifact output directory (default: artifacts/sales-forecasting)",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=HORIZON,
        help="Forecast horizon in months (default: 24)",
    )
    parser.add_argument("--no-plot", action="store_true", help="Skip the PNG chart")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        outcome = run_pipeline(
            args.data,
            args.output,
            horizon=args.horizon,
            plot=not args.no_plot,
        )
    except (prepare.SalesDataError, PipelineError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    prepared = outcome["prepared"]
    result = outcome["result"]
    accuracy = result["metrics"]["accuracy"]
    selected = result["backtests"].selected
    print(f"[data] {prepared.report.consolidated_rows} consolidated months "
          f"({prepared.report.start} -> {prepared.report.end})")
    print(f"[model] {selected.name} ({selected.kind})")
    print(f"[test] MSE={accuracy['mse_usd2']:.2f} USD^2 "
          f"RMSE={accuracy['rmse_usd']:.2f} USD R2={accuracy['r2']:.4f}")
    print(f"[test] RMSE={accuracy['rmse_pct_mean_revenue']:.2f}% of mean monthly revenue")
    for name, path in outcome["paths"].items():
        print(f"[artifact] {name}: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
