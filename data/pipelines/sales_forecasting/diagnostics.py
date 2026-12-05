"""Leakage-safe temporal evaluation of the trained Nexova revenue forecaster.

This module answers the technical-evaluation ticket:

1. Is the model underfitting, overfitting, or reasonably well fitted?
2. How stable is it when the training portion changes?
3. What specific corrective action should be taken?

It uses ``sklearn.model_selection.TimeSeriesSplit`` (chronological, no shuffling)
over the *training* partition only. Features for each fold are built from that
fold's own training window, and validation months are forecast recursively from
that window, so no lag/rolling feature or actual future revenue can cross the
fold boundary. The frozen 2024-2025 holdout is never touched here.

The metric convention and the overfit/underfit decision thresholds are documented
in the generated ``data/eval/evaluation_report.md``.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import TimeSeriesSplit

from . import prepare, train as sales_train
from .evaluate import regression_metrics
from .visualize import plot_learning_curve

DEFAULT_N_SPLITS = 5
DEFAULT_TEST_SIZE = 12

# Pre-registered diagnosis thresholds (relative pattern is the primary evidence;
# these only pick the label). Documented in the generated report.
OVERFIT_GAP_RATIO = 1.5
UNDERFIT_TRAIN_RMSE_PCT = 8.0


class DiagnosticsError(RuntimeError):
    """Raised when temporal evaluation cannot proceed."""


@dataclass(frozen=True)
class FoldResult:
    """One chronological cross-validation fold."""

    fold: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    val_start: pd.Timestamp
    val_end: pd.Timestamp
    train_size: int
    val_size: int
    usable_train_size: int
    train_mae_usd: float
    train_rmse_usd: float
    val_mae_usd: float
    val_rmse_usd: float
    val_mean_signed_error_usd: float
    train_indices: tuple[int, ...]
    val_indices: tuple[int, ...]
    val_predictions: tuple[float, ...]

    def as_dict(self) -> dict:
        return {
            "fold": self.fold,
            "train_start": str(self.train_start.date()),
            "train_end": str(self.train_end.date()),
            "val_start": str(self.val_start.date()),
            "val_end": str(self.val_end.date()),
            "train_size": self.train_size,
            "val_size": self.val_size,
            "usable_train_size": self.usable_train_size,
            "train_mae_usd": self.train_mae_usd,
            "train_rmse_usd": self.train_rmse_usd,
            "val_mae_usd": self.val_mae_usd,
            "val_rmse_usd": self.val_rmse_usd,
            "val_mean_signed_error_usd": self.val_mean_signed_error_usd,
            "train_indices": list(self.train_indices),
            "val_indices": list(self.val_indices),
            "val_predictions": list(self.val_predictions),
        }


@dataclass(frozen=True)
class TemporalCVResult:
    """Fold-level results plus mean +/- standard deviation aggregates."""

    folds: list[FoldResult]
    n_splits: int
    test_size: int
    model_name: str
    mean_revenue_usd: float
    mean_train_mae_usd: float
    std_train_mae_usd: float
    mean_train_rmse_usd: float
    std_train_rmse_usd: float
    mean_val_mae_usd: float
    std_val_mae_usd: float
    mean_val_rmse_usd: float
    std_val_rmse_usd: float

    def as_dict(self) -> dict:
        return {
            "method": "sklearn.model_selection.TimeSeriesSplit",
            "n_splits": self.n_splits,
            "test_size": self.test_size,
            "shuffle": False,
            "model": self.model_name,
            "mean_revenue_usd": self.mean_revenue_usd,
            "folds": [fold.as_dict() for fold in self.folds],
            "aggregate": {
                "train_mae": {
                    "mean_usd": self.mean_train_mae_usd,
                    "std_usd": self.std_train_mae_usd,
                },
                "train_rmse": {
                    "mean_usd": self.mean_train_rmse_usd,
                    "std_usd": self.std_train_rmse_usd,
                },
                "val_mae": {
                    "mean_usd": self.mean_val_mae_usd,
                    "std_usd": self.std_val_mae_usd,
                },
                "val_rmse": {
                    "mean_usd": self.mean_val_rmse_usd,
                    "std_usd": self.std_val_rmse_usd,
                },
            },
        }


def default_spec() -> sales_train.CandidateSpec:
    """The selected production configuration (``trend + RF residual``)."""

    params = dict(sales_train.PARAM_CANDIDATES[0])
    return sales_train.CandidateSpec(
        name="trend_plus_rf_residual",
        kind="trend_plus_rf_residual",
        params=params,
        factory=lambda p=params: sales_train.ResidualTrendForecaster(p),
    )


def temporal_splits(
    n_samples: int,
    *,
    n_splits: int = DEFAULT_N_SPLITS,
    test_size: int = DEFAULT_TEST_SIZE,
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return chronological (train, validation) index pairs with no shuffling."""

    if n_samples <= 0:
        raise DiagnosticsError("Training frame is empty; cannot cross-validate")
    if n_splits < 2:
        raise DiagnosticsError("At least 2 folds are required")
    if test_size < 1:
        raise DiagnosticsError("test_size must be a positive integer")
    if n_splits * test_size >= n_samples:
        raise DiagnosticsError(
            f"{n_splits} folds of {test_size} months need more than {n_samples} "
            "observed training months (no room left to fit)"
        )

    splitter = TimeSeriesSplit(n_splits=n_splits, test_size=test_size)
    return [
        (np.asarray(train_idx), np.asarray(val_idx))
        for train_idx, val_idx in splitter.split(np.arange(n_samples))
    ]


def _validate_train_frame(train_frame: pd.DataFrame) -> None:
    if train_frame is None or train_frame.empty:
        raise DiagnosticsError("Training frame is empty; cannot cross-validate")
    if not isinstance(train_frame.index, pd.DatetimeIndex):
        raise DiagnosticsError("Training frame index must be a month-start DatetimeIndex")
    if "revenue_usd" not in train_frame.columns:
        raise DiagnosticsError("Training frame must contain a 'revenue_usd' column")
    if not train_frame.index.is_monotonic_increasing:
        raise DiagnosticsError(
            "Training frame must be sorted chronologically for time-aware validation"
        )
    if not train_frame.index.is_unique:
        raise DiagnosticsError("Training frame index must be unique")


def _assert_fold_is_chronological(
    train_idx: np.ndarray, val_idx: np.ndarray, fold: int
) -> None:
    if train_idx.size == 0 or val_idx.size == 0:
        raise DiagnosticsError(f"Fold {fold} has an empty train or validation block")
    if np.any(np.diff(train_idx) <= 0) or np.any(np.diff(val_idx) <= 0):
        raise DiagnosticsError(f"Fold {fold} indices are not strictly increasing")
    if int(train_idx.max()) >= int(val_idx.min()):
        raise DiagnosticsError(f"Fold {fold} mixes or reorders train/validation data")
    if np.intersect1d(train_idx, val_idx).size:
        raise DiagnosticsError(f"Fold {fold} train and validation indices overlap")


def _std(values: list[float]) -> float:
    if len(values) <= 1:
        return 0.0
    return float(np.std(values, ddof=1))


def cross_validate_temporal(
    train_frame: pd.DataFrame,
    *,
    n_splits: int = DEFAULT_N_SPLITS,
    test_size: int = DEFAULT_TEST_SIZE,
    spec: sales_train.CandidateSpec | None = None,
) -> TemporalCVResult:
    """Run leakage-safe growing-window cross-validation on the training set.

    Each fold fits only on its own training slice. Validation months are forecast
    recursively from that slice, so both lag/rolling features and the target
    history stop at the fold's training boundary.
    """

    _validate_train_frame(train_frame)
    splits = temporal_splits(len(train_frame), n_splits=n_splits, test_size=test_size)
    spec = spec or default_spec()

    folds: list[FoldResult] = []
    for fold_number, (train_idx, val_idx) in enumerate(splits, start=1):
        _assert_fold_is_chronological(train_idx, val_idx, fold_number)

        train_slice = train_frame.iloc[train_idx]
        val_slice = train_frame.iloc[val_idx]

        forecaster = spec.factory()
        forecaster.fit(train_slice)  # type: ignore[attr-defined]

        fitted = forecaster.fitted_values(train_slice)  # type: ignore[attr-defined]
        train_actual = train_slice.loc[fitted.index, "revenue_usd"]
        train_metrics = regression_metrics(train_actual, fitted)

        forecast = forecaster.forecast(train_slice, len(val_slice))  # type: ignore[attr-defined]
        predicted = forecast["prediction"].reindex(val_slice.index)
        if predicted.isna().any():
            raise DiagnosticsError(
                f"Fold {fold_number} produced missing validation predictions"
            )
        val_metrics = regression_metrics(val_slice["revenue_usd"], predicted)

        folds.append(
            FoldResult(
                fold=fold_number,
                train_start=train_slice.index[0],
                train_end=train_slice.index[-1],
                val_start=val_slice.index[0],
                val_end=val_slice.index[-1],
                train_size=int(len(train_slice)),
                val_size=int(len(val_slice)),
                usable_train_size=int(len(fitted)),
                train_mae_usd=float(train_metrics["mae_usd"]),
                train_rmse_usd=float(train_metrics["rmse_usd"]),
                val_mae_usd=float(val_metrics["mae_usd"]),
                val_rmse_usd=float(val_metrics["rmse_usd"]),
                val_mean_signed_error_usd=float(val_metrics["mean_signed_error_usd"]),
                train_indices=tuple(int(i) for i in train_idx),
                val_indices=tuple(int(i) for i in val_idx),
                val_predictions=tuple(float(x) for x in predicted.to_numpy()),
            )
        )

    train_mae = [fold.train_mae_usd for fold in folds]
    train_rmse = [fold.train_rmse_usd for fold in folds]
    val_mae = [fold.val_mae_usd for fold in folds]
    val_rmse = [fold.val_rmse_usd for fold in folds]

    return TemporalCVResult(
        folds=folds,
        n_splits=n_splits,
        test_size=test_size,
        model_name=spec.name,
        mean_revenue_usd=float(train_frame["revenue_usd"].mean()),
        mean_train_mae_usd=float(np.mean(train_mae)),
        std_train_mae_usd=_std(train_mae),
        mean_train_rmse_usd=float(np.mean(train_rmse)),
        std_train_rmse_usd=_std(train_rmse),
        mean_val_mae_usd=float(np.mean(val_mae)),
        std_val_mae_usd=_std(val_mae),
        mean_val_rmse_usd=float(np.mean(val_rmse)),
        std_val_rmse_usd=_std(val_rmse),
    )


def diagnose(result: TemporalCVResult) -> dict:
    """Classify fit quality from the learning-curve gap and convergence."""

    mean_revenue = result.mean_revenue_usd
    train_pct = (
        100.0 * result.mean_train_rmse_usd / mean_revenue if mean_revenue else math.inf
    )
    val_pct = (
        100.0 * result.mean_val_rmse_usd / mean_revenue if mean_revenue else math.inf
    )
    gap_ratio = (
        result.mean_val_rmse_usd / result.mean_train_rmse_usd
        if result.mean_train_rmse_usd > 0
        else math.inf
    )
    stability_cv_pct = (
        100.0 * result.std_val_rmse_usd / result.mean_val_rmse_usd
        if result.mean_val_rmse_usd > 0
        else math.inf
    )

    if gap_ratio >= OVERFIT_GAP_RATIO:
        label = "overfitting"
        rationale = (
            "Training error is much lower than validation error "
            f"(mean train RMSE {result.mean_train_rmse_usd:,.0f} USD vs validation "
            f"{result.mean_val_rmse_usd:,.0f} USD, gap ratio {gap_ratio:.2f}x). "
            "A wide, persistent train/validation gap is the textbook overfitting "
            "pattern: the model fits idiosyncratic training noise that does not "
            "generalise to the next chronological months."
        )
        corrective_action = (
            "Reduce variance in the Random Forest residual component before adding "
            "data: cap `max_depth` (e.g. 4-6), raise `min_samples_leaf` (>= 3) and "
            "lower `max_features` (e.g. 0.6), then re-run this exact temporal CV and "
            "confirm the train/validation gap narrows without raising mean validation "
            "RMSE. Adding more data or increasing complexity would not address a "
            "variance-dominated gap, which is why it is not the first action here."
        )
    elif train_pct >= UNDERFIT_TRAIN_RMSE_PCT:
        label = "underfitting"
        rationale = (
            "The model already fails on the training data "
            f"(mean train RMSE {train_pct:.2f}% of mean revenue) and the curves "
            "converge rather than diverge, so the error is bias-dominated."
        )
        corrective_action = (
            "Increase capacity and signal before adding data: add explicit August and "
            "January-February seasonal flags and richer lag structure, and evaluate a "
            "slightly deeper Random Forest, then re-run the temporal CV. Adding more "
            "data is not the first response because the model already misses the "
            "training pattern."
        )
    else:
        label = "well fitted"
        rationale = (
            "Training and validation errors are close and low "
            f"(mean train RMSE {result.mean_train_rmse_usd:,.0f} USD vs validation "
            f"{result.mean_val_rmse_usd:,.0f} USD, gap ratio {gap_ratio:.2f}x), so the "
            "curves converge at a low error and the model is reasonably well fitted."
        )
        corrective_action = (
            "Freeze this configuration and monitor it; expand to a rolling-origin "
            "backtest as more history arrives. Do not change model complexity, because "
            "the evidence does not show a bias/variance problem to correct."
        )

    return {
        "label": label,
        "gap_ratio": float(gap_ratio),
        "train_rmse_pct_mean_revenue": float(train_pct),
        "val_rmse_pct_mean_revenue": float(val_pct),
        "stability_cv_pct": float(stability_cv_pct),
        "mean_train_rmse_usd": result.mean_train_rmse_usd,
        "mean_val_rmse_usd": result.mean_val_rmse_usd,
        "thresholds": {
            "overfit_gap_ratio": OVERFIT_GAP_RATIO,
            "underfit_train_rmse_pct": UNDERFIT_TRAIN_RMSE_PCT,
        },
        "rationale": rationale,
        "corrective_action": corrective_action,
    }


def _usd(value: float) -> str:
    return f"${value:,.2f}"


def _pct(value: float) -> str:
    return f"{value:.2f}%"


def save_learning_curve(result: TemporalCVResult, output_path: str | Path) -> Path:
    """Write the two-panel RMSE/MAE learning curve."""

    return plot_learning_curve(
        [fold.as_dict() for fold in result.folds],
        output_path,
    )


def render_evaluation_report(
    result: TemporalCVResult,
    diagnosis: dict,
    output_path: str | Path,
    *,
    dataset: dict | None = None,
    split: dict | None = None,
    generated_at_utc: str | None = None,
) -> Path:
    """Render the technical evaluation report as Markdown."""

    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    generated_at_utc = generated_at_utc or datetime.now(timezone.utc).isoformat()

    dataset = dataset or {}
    split = split or {}

    fold_rows = "\n".join(
        "| {fold} | {tr} -> {te} | {va} -> {vb} | {n} | {mae_t} | {rmse_t} | "
        "{mae_v} | {rmse_v} |".format(
            fold=fold.fold,
            tr=fold.train_start.strftime("%Y-%m"),
            te=fold.train_end.strftime("%Y-%m"),
            va=fold.val_start.strftime("%Y-%m"),
            vb=fold.val_end.strftime("%Y-%m"),
            n=fold.train_size,
            mae_t=_usd(fold.train_mae_usd),
            rmse_t=_usd(fold.train_rmse_usd),
            mae_v=_usd(fold.val_mae_usd),
            rmse_v=_usd(fold.val_rmse_usd),
        )
        for fold in result.folds
    )

    train_size_range = (
        f"{result.folds[0].train_size} -> {result.folds[-1].train_size} months"
        if result.folds
        else "n/a"
    )

    report = f"""# Nexova revenue model - technical evaluation

Generated by `scripts/evaluate_sales_forecast.py` at {generated_at_utc}.

## Ticket summary

The tech lead requested a formal technical evaluation of the trained Nexova
consolidated-revenue forecaster before promotion to staging. This report answers
the three ticket questions with evidence: fit quality, stability across training
windows, and a specific corrective action.

## Setup

| Item | Value |
| --- | --- |
| Target | Monthly consolidated revenue (`revenue_usd`) |
| Model | `{result.model_name}` (Random Forest with a linear-trend component) |
| Training partition | {split.get('train_start', 'n/a')} -> {split.get('train_end', 'n/a')} |
| Held-out test partition | {split.get('test_start', 'n/a')} -> {split.get('test_end', 'n/a')} (not used here) |
| Validation method | `TimeSeriesSplit(n_splits={result.n_splits}, test_size={result.test_size})`, shuffling disabled |
| Training sizes evaluated | {train_size_range} |
| Source rows | {dataset.get('consolidated_rows', 'n/a')} consolidated months |
| Source checksum | `{dataset.get('source_checksum', 'n/a')}` |

The temporal cross-validation runs **only over the eight-year training partition**.
The frozen 2024-2025 holdout is never used to fit, select, calibrate or diagnose
anything here, so no test-set information leaks into this evaluation.

### Leakage safeguards

1. `TimeSeriesSplit` never shuffles and preserves chronological order within every fold.
2. For each fold, the model is fitted on that fold's training slice only; lag and
   rolling features are therefore built from that window and cannot peek across the
   fold boundary.
3. Validation months are forecast *recursively* from the training slice (predictions
   fed back, never actual future revenue), matching the deployment protocol.
4. A unit test in `tests/pipelines/test_sales_cross_validation.py` asserts the fold
   indices are strictly increasing with `max(train) < min(validation)`, and that
   mutating validation actuals does not change the fold's predictions.

## Temporal cross-validation results

| Fold | Train window | Validation window | Train months | Train MAE | Train RMSE | Validation MAE | Validation RMSE |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
{fold_rows}

### Mean +/- standard deviation across folds

| Metric | Training | Validation |
| --- | ---: | ---: |
| MAE | {_usd(result.mean_train_mae_usd)} +/- {_usd(result.std_train_mae_usd)} | {_usd(result.mean_val_mae_usd)} +/- {_usd(result.std_val_mae_usd)} |
| RMSE | {_usd(result.mean_train_rmse_usd)} +/- {_usd(result.std_train_rmse_usd)} | {_usd(result.mean_val_rmse_usd)} +/- {_usd(result.std_val_rmse_usd)} |

Validation RMSE dispersion across folds is {_pct(diagnosis['stability_cv_pct'])} of
its mean (coefficient of variation). A lower value means the model's accuracy is
more stable when the training window changes; this is the direct answer to the
stability question.

## Learning curve

![Learning curve: training vs validation error by training-set size](learning_curve.png)

The figure plots training error (in-sample) and validation error (out-of-sample,
recursive) against the number of training months. Per the ticket's bias/variance
guidance:

- both curves high and converged -> underfitting,
- wide, persistent train/validation gap -> overfitting,
- both curves low and close -> reasonably well fitted.

Training error is in-sample and therefore optimistic; validation error is a
multi-step recursive forecast. The gap is therefore a *conservative* overfitting
signal, and the absolute validation error is the figure that matters for
promotion.

## Metric selection: MAE vs RMSE

Both metrics are computed for training and validation. **RMSE is the primary
metric for promotion; MAE is reported as the interpretable companion.**

- MAE (mean absolute error) is the average dollar miss per month and is easy for
  Marcos and Laura to read.
- RMSE (root mean squared error) penalises large misses quadratically.

For Nexova, the expensive error is **hiding a genuine revenue drop**. The briefing
states Laura must tell apart a normal August slowdown from an anomalous drop that
deserves immediate attention. A model that overestimates revenue in a genuinely
bad month masks that drop; that large miss is exactly what RMSE punishes most.
MAE, by averaging, can understate how bad the worst months are. RMSE therefore
better reflects the business cost of missing an anomaly, which is why it is the
primary metric. (The briefing frames the cost through anomaly detection rather
than an explicit asymmetric dollar ratio, so this is a reasoned choice, not a
claimed cost table.)

## Diagnosis: **{diagnosis['label']}**

Evidence:

- Mean training RMSE: {_usd(diagnosis['mean_train_rmse_usd'])} ({_pct(diagnosis['train_rmse_pct_mean_revenue'])} of mean monthly revenue).
- Mean validation RMSE: {_usd(diagnosis['mean_val_rmse_usd'])} ({_pct(diagnosis['val_rmse_pct_mean_revenue'])} of mean monthly revenue).
- Validation/training RMSE gap ratio: {diagnosis['gap_ratio']:.2f}x.

{diagnosis['rationale']}

The label follows a pre-registered rule: `gap_ratio >= {diagnosis['thresholds']['overfit_gap_ratio']:.2f}` ->
overfitting; otherwise `train RMSE >= {diagnosis['thresholds']['underfit_train_rmse_pct']:.1f}%` of mean revenue ->
underfitting; otherwise well fitted. The raw numbers above are the primary
evidence; the thresholds only select the label.

## Corrective action

{diagnosis['corrective_action']}

Any candidate fix must be re-scored with this same temporal CV. It must **not** be
tuned against the 2024-2025 holdout, which stays frozen as out-of-sample evidence.

## Limitations

1. Only {result.folds[-1].train_size if result.folds else 0} usable training months cap the largest fold; drift and stability estimates are coarse.
2. Training error is in-sample while validation error is multi-step recursive, so part
   of the observed gap is methodological rather than pure overfitting; the report
   treats the gap conservatively and leans on the absolute validation error.
3. Fold-level standard deviations come from {result.n_splits} windows only, so they are indicative, not precise confidence intervals.
4. This evaluation isolates fit quality and stability; the existing holdout metrics,
   PSI, Gini and K2 diagnostics remain documented in
   `docs/sales-forecasting/evaluation.md`.

## Reproduce

```powershell
uv sync
uv run python scripts/evaluate_sales_forecast.py --data data/raw/nexova_sales.csv --output data/eval
uv run pytest tests/pipelines/test_sales_cross_validation.py -q
```

Artifacts: `data/eval/cv_results.json`, `data/eval/learning_curve.png`, and this report.
"""
    path.write_text(report, encoding="utf-8")
    return path


def _json_safe(value):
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


def run_evaluation(
    data_path: str | Path = "data/raw/nexova_sales.csv",
    output_dir: str | Path = "data/eval",
    *,
    n_splits: int = DEFAULT_N_SPLITS,
    test_size: int = DEFAULT_TEST_SIZE,
    plot: bool = True,
) -> dict:
    """Load the real dataset, cross-validate, and write all evaluation artifacts."""

    prepared = prepare.load_sales_csv(
        data_path,
        expected_start=prepare.TRAIN_START,
        expected_end=prepare.TEST_END,
    )
    train_frame, test_frame = prepare.split_train_test(prepared.frame)

    result = cross_validate_temporal(
        train_frame, n_splits=n_splits, test_size=test_size
    )
    diagnosis = diagnose(result)

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    split = {
        "train_start": str(train_frame.index.min().date()),
        "train_end": str(train_frame.index.max().date()),
        "test_start": str(test_frame.index.min().date()),
        "test_end": str(test_frame.index.max().date()),
    }

    payload = {
        "dataset": prepared.report.as_dict(),
        "split": split,
        **result.as_dict(),
        "diagnosis": diagnosis,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    cv_path = output_path / "cv_results.json"
    with open(cv_path, "w", encoding="utf-8") as handle:
        json.dump(_json_safe(payload), handle, indent=2)

    paths: dict[str, Path] = {"cv_results": cv_path}

    if plot:
        paths["learning_curve"] = save_learning_curve(
            result, output_path / "learning_curve.png"
        )

    paths["report"] = render_evaluation_report(
        result,
        diagnosis,
        output_path / "evaluation_report.md",
        dataset=prepared.report.as_dict(),
        split=split,
        generated_at_utc=payload["generated_at_utc"],
    )
    return {"result": result, "diagnosis": diagnosis, "paths": paths}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate the trained Nexova revenue forecaster (temporal CV)."
    )
    parser.add_argument(
        "--data",
        default="data/raw/nexova_sales.csv",
        help="Path to the raw sales CSV (default: data/raw/nexova_sales.csv)",
    )
    parser.add_argument(
        "--output",
        default="data/eval",
        help="Artifact output directory (default: data/eval)",
    )
    parser.add_argument(
        "--folds",
        type=int,
        default=DEFAULT_N_SPLITS,
        help="Number of temporal CV folds (default: 5)",
    )
    parser.add_argument(
        "--test-size",
        type=int,
        default=DEFAULT_TEST_SIZE,
        help="Validation months per fold (default: 12)",
    )
    parser.add_argument("--no-plot", action="store_true", help="Skip the PNG curve")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        outcome = run_evaluation(
            args.data,
            args.output,
            n_splits=args.folds,
            test_size=args.test_size,
            plot=not args.no_plot,
        )
    except (prepare.SalesDataError, DiagnosticsError) as exc:
        print(f"[error] {exc}")
        return 1

    result: TemporalCVResult = outcome["result"]
    diagnosis = outcome["diagnosis"]
    print(
        f"[cv] {result.n_splits} folds, {result.test_size}-month validation blocks"
    )
    print(
        f"[train] RMSE={result.mean_train_rmse_usd:,.2f} +/- "
        f"{result.std_train_rmse_usd:,.2f} USD"
    )
    print(
        f"[validation] RMSE={result.mean_val_rmse_usd:,.2f} +/- "
        f"{result.std_val_rmse_usd:,.2f} USD"
    )
    print(
        f"[validation] MAE={result.mean_val_mae_usd:,.2f} +/- "
        f"{result.std_val_mae_usd:,.2f} USD"
    )
    print(f"[diagnosis] {diagnosis['label']} (gap {diagnosis['gap_ratio']:.2f}x)")
    for name, path in outcome["paths"].items():
        print(f"[artifact] {name}: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
