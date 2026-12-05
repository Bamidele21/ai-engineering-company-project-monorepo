# Nexova sales forecasting

Random Forest regression that forecasts Nexova's **monthly consolidated
revenue**. History is split strictly by calendar: the first 8 years
(2016-01 → 2023-12, 96 months) train the model and the final 2 years
(2024-01 → 2025-12, 24 months) are held out for evaluation.

The required entry point is `scripts/train_sales_forecast.py`, which delegates
to this package.

## Run

From the repository root:

```powershell
uv sync
uv run python scripts/train_sales_forecast.py `
  --data data/raw/nexova_sales.csv `
  --output artifacts/sales-forecasting
```

Options:

| Flag | Default | Meaning |
| --- | --- | --- |
| `--data` | `data/raw/nexova_sales.csv` | Raw sales CSV (exact five-column schema). |
| `--output` | `artifacts/sales-forecasting` | Destination for metrics, predictions, model, chart. |
| `--horizon` | `24` | Forecast horizon in months (must equal the test length). |
| `--no-plot` | off | Skip `forecast_vs_actual.png`. |

## Modules

| File | Responsibility |
| --- | --- |
| `prepare.py` | Schema/date/revenue validation, consolidated selection, checksum, 96/24 split. |
| `features.py` | Calendar features, causal lags (1/3/12) and shifted rolling means (3/12), recursive feature rows. |
| `train.py` | Random Forest + `trend + RF residual` candidates, seasonal-naïve and trend baselines, expanding-window backtests, selection. |
| `evaluate.py` | MSE/RMSE/MAE/R², revenue PSI, normalised Gini, D'Agostino K², empirical intervals and coverage. |
| `visualize.py` | Actual vs predicted chart with the variability band. |
| `__main__.py` | End-to-end orchestration and CLI. |

## Prediction contract

- Target: `revenue_usd` from `business_line == "consolidated"`.
- `active_contracts` and `avg_contract_value_usd` are **excluded** from the
  initial feature set because they are not known in advance at forecast time.
  Using same-month values would leak the target (their product closely tracks
  revenue).
- Revenue is strictly positive and the consolidated monthly history is
  continuous. Missing/duplicate months, zero/negative/non-finite revenue and
  malformed dates fail validation rather than being imputed.

## Features

Calendar: `month_of_year`, `quarter`, `elapsed_months`, `month_sin`,
`month_cos`.

Causal revenue features (all use prior months only):
`revenue_lag_1`, `revenue_lag_3`, `revenue_lag_12`,
`revenue_roll_mean_3`, `revenue_roll_mean_12` (rolling windows are shifted by
one month first).

Warm-up: the first 12 training months cannot supply a 12-month lag, so 96 raw
training months yield **84 usable** fitted months. This is reported in
`metrics.json`.

## Model choice

`RandomForestRegressor` (seeded, `random_state=42`) is the selected algorithm:
the dataset is small, relationships may be non-linear, preprocessing is modest
and a restrained tuning budget is appropriate. Random Forest does not require
feature scaling, so none is applied.

A small predefined search over `n_estimators`, `max_depth`,
`min_samples_leaf` and `max_features` is scored with **complete recursive
24-month forecasts** on expanding-window folds inside 2016–2023:

1. train 2016–2019 → forecast 2020–2021;
2. train 2016–2021 → forecast 2022–2023.

Because trees do not extrapolate the positive growth trend well, a
`trend + Random Forest residual` candidate is also evaluated and is selected
only if it wins on validation RMSE. The final configuration is frozen before the
2024–2025 test is scored.

## Leakage guarantees

- `max(train_month) < min(test_month)`; the partitions are disjoint.
- Future contract columns are never features.
- The recursive forecast appends **predictions** (not actual test revenue) to
  the history before building the next month's features.
- Altering only 2024–2025 revenue cannot change the fitted model, the selected
  configuration, the calibrated interval or the predictions (tests assert this).

## Outputs

`artifacts/sales-forecasting/` (regenerable, git-ignored):

- `metrics.json` — metrics, dataset checksum, selected model, backtests,
  interval, versions and limitations.
- `predictions.csv` — `month`, `actual_revenue_usd`, `predicted_revenue_usd`,
  `lower_bound_usd`, `upper_bound_usd`.
- `forecast_vs_actual.png` — actual/predicted lines plus the shaded band.
- `model.joblib` — fitted forecaster (not committed).

Curated submission evidence lives in `docs/sales-forecasting/evidence/`.

## Technical evaluation (`diagnostics.py`)

The forecasting model has a dedicated evaluation step for the tech-lead ticket:
is it underfitting, overfitting, or well fitted, how stable is it, and what
specific fix is warranted.

```powershell
uv run python scripts/evaluate_sales_forecast.py `
  --data data/raw/nexova_sales.csv `
  --output data/eval
```

- **Method:** `TimeSeriesSplit(n_splits=5, test_size=12)` over the 2016–2023
  training partition only (the 2024–2025 holdout is untouched). Each fold fits on
  its own training window and forecasts validation months recursively, so lag and
  rolling features cannot leak across the fold boundary.
- **Outputs:** `data/eval/learning_curve.png` (training vs validation RMSE and MAE
  by training-set size), `data/eval/cv_results.json`, and
  `data/eval/evaluation_report.md` (per-fold metrics, mean ± standard deviation,
  MAE-vs-RMSE business justification, explicit fit diagnosis, corrective action).
- **Diagnosis rule (pre-registered):** validation/training RMSE gap ≥ 1.5 →
  overfitting; else training RMSE ≥ 8% of mean revenue → underfitting; else well
  fitted. The raw numbers are the primary evidence; the thresholds pick the label.

## Tests

```powershell
uv run pytest tests/pipelines/test_sales_preparation.py `
  tests/pipelines/test_sales_features.py `
  tests/pipelines/test_sales_training.py `
  tests/pipelines/test_sales_evaluation.py -q
```

Covers happy, edge and failure paths plus the leakage guarantees above.

## Limitations

- Only 84 usable training months and 24 held-out months; uncertainty and drift
  estimates are approximate.
- Revenue PSI measures the distribution shift of total revenue, which
  conflates genuine growth with drift. Underlying business-line mix PSI is
  **unavailable** because the data only contains consolidated totals.
- K² is D'Agostino's residual-normality statistic, not a prediction-accuracy
  score.
- The variability band is a pooled empirical calibration from training-period
  backtests, not a guaranteed-coverage prediction interval.
