# Nexova Sales Forecasting — Regression Implementation Plan

## 1. Objective and planning status

Build a reproducible regression pipeline that forecasts Nexova's monthly consolidated revenue, trains on the first eight years of supplied history, and evaluates on the final two years. Deliver documented metrics, an actual-versus-predicted chart with a variability band, and automated leakage tests.

Laura (CEO) will use this evidence to decide whether revenue forecasting is reliable enough to justify investment in an executive dashboard. Explain results for Marcos (Sales) and Javier (Operations), especially the difference between expected August hiring slowdowns and unexpectedly weak revenue.

This document is an implementation plan; model training and performance validation remain future work.

### Context and evidence

| Source | Findings and implications |
| --- | --- |
| User-provided assignment screenshots | Require the supplied company dataset, chronological 8-year/2-year split, XGBoost or Random Forest, MSE/PSI/Gini/K2, a variability plot, pipeline tests, and `uv` dependency management. |
| `regression-model-briefing.md` | Reviewed after the user populated it. Defines the consolidated target, exact schema, positive revenue, complete monthly history, alternating growth, Spanish/Miami hiring seasonality, business metric interpretation, and required training script under `scripts/`. |
| `CONTEXT.md` | Establishes Nexova's HR consulting, talent acquisition, outsourcing, and corporate training context. It does not define the sales dataset or the required K2 formula. |
| `data/raw/nexova_sales.csv` | Contains 120 monthly records, January 2016 through December 2025, with the five columns listed below. |
| `data/pipelines/pyproject.toml` | Existing `uv` project supports the ETL/RAG pipeline. No root `pyproject.toml` was found during planning. |
| `scripts/README.md` and `scripts/context.md` | README supports reproducible helper scripts; scoped context describes an older candidate-utilities milestone. The regression briefing governs the new forecasting script. |
| `AGENTS.md` and `.agents/rules/` | Require company alignment, protected-path discipline, and happy/edge/failure test coverage for functional changes. |
| `memory-bank/` | The project brief and parts of the technical context are stale; current source files and assignment requirements take precedence. |

### Prerequisites to resolve

1. Confirm the exact **K2 Score** definition, which remains unspecified in the populated briefing. It is not a standard scikit-learn regression metric. Do not silently replace it with R². If the assignment means D'Agostino's K², report it as a residual-normality statistic with its p-value, not prediction accuracy.
2. Confirm the required Gini convention and acceptance of the PSI data limitation and dimensionally valid percentage-error formulas in section 8.
3. Confirm that the assignment expects a fixed-origin 24-month forecast. This plan uses that stricter interpretation; a monthly rolling forecast must be labelled separately if later requested.

The company context is now available. The K2 definition and metric interpretation decisions remain open before final specification sign-off; preparation and split-test work can proceed independently.

## 2. Dataset and prediction contract

Use `data/raw/nexova_sales.csv` directly. Do not generate or simulate a replacement dataset or modify the raw file.

| Column | Expected interpretation | Modelling decision |
| --- | --- | --- |
| `month` | First day of the reported month (`YYYY-MM-01`) | Parse as a date; enforce first-of-month dates and monthly continuity; derive calendar features. |
| `revenue_usd` | Monthly consolidated revenue in USD | Strictly positive regression target from `consolidated` rows. |
| `active_contracts` | Number of active contracts | Validate; exclude from the initial forecasting feature set unless future availability is established. |
| `avg_contract_value_usd` | Average contract value in USD | Validate; apply the same availability restriction as active contracts. |
| `business_line` | `headhunting`, `outsourcing`, `training`, or `consolidated` | Select `consolidated` rows for modelling before checking monthly uniqueness; exclude the currently constant predictor. |

The briefing specifies these existing patterns:

- Base annual growth `X = 4%`, variation `Y = 3%`: underlying growth alternates between `X + Y = 7%` and `X - Y = 1%`, always positive.
- August revenue is 15–25% below the average because Spanish summer holidays slow corporate hiring.
- January–February revenue is 15–20% above the average because clients renew budgets and hiring plans.
- Other months fluctuate moderately (±5%) around the annual growth trend.
- The supplied data was generated deterministically with `random_state=42`; use the supplied file, not a regenerated version.

Quantify annual growth and seasonal indices using training data, explain how lag/calendar features represent these patterns, and compare forecast behaviour against them after evaluation. Treat the ranges as contextual generation patterns rather than exact hard assertions on every noisy observed row. Do not hardcode future revenues or the known growth alternation as forecast answers.

The business output is monthly consolidated revenue, not separate forecasts for Nexova's three service lines: this dataset does not contain that breakdown.

The approximate 45% outsourcing / 35% headhunting / 20% training shares are business context only. They do not establish observed monthly mix and must not be used to fabricate rows, features, or mix-drift evidence.

## 3. Environment and repository setup

1. Inspect the current branch and working tree. Preserve existing work, including the currently untracked raw CSV and briefing.
2. At implementation kickoff, establish the appropriate `main` baseline and create the assignment branch using `git switch -c feature/sales-forecast-model` without overwriting local work.
3. Verify `uv --version`. If installation is necessary, use the official Windows-compatible installation procedure rather than the screenshot's POSIX shell command.
4. Follow the assignment's root-project convention: run `uv init` at the repository root only if no root `pyproject.toml` exists at implementation time. Keep the existing nested pipeline and backend projects intact.
5. Add dependencies through `uv`:

   ```powershell
   uv add pandas numpy scikit-learn matplotlib joblib
   uv add --dev pytest
   ```

6. Add `scipy` explicitly if the confirmed K2 definition requires it. Do not install XGBoost for the proposed Random Forest implementation.
7. Record Python/package versions and use `random_state=42` for reproducible model fitting. Manage only the root project metadata and lockfile belonging to this task.

Do not use `pip install` or `pipenv`. Re-check module discovery and root test configuration so existing ETL/backend suites are not inadvertently collected by the forecasting command.

## 4. Data validation and preparation

Implement a loader and validator that:

- Requires the exact five-column schema and reports unexpected or missing columns.
- Rejects empty input, malformed/non-first-of-month dates, duplicate consolidated months, missing months, and an unexpected date range.
- Checks numeric types, finite values, strictly positive revenue, nonnegative contract values, and nonnegative integral contract counts. Zero revenue is invalid under the briefing.
- Validates business-line labels against the briefing, explicitly selects `consolidated`, reports any excluded line-level rows, and fails if consolidated history is absent or incomplete. Never sum consolidated and component rows together.
- Reports missingness before training. Missing dates or revenue targets fail validation; do not impute target labels or silently drop months and undermine the required split.
- Fits any necessary predictor imputer only on the relevant training fold. Never backfill from future observations.
- Leaves expected lag warm-up rows separate from genuine source-data quality failures.

Random Forest does not require feature scaling. Document that decision explicitly. If a later modelling component requires scaling, fit its scaler only on training data and save it with the fitted pipeline.

**Output:** data-quality summary, source checksum, schema validation, and a validated chronological dataset.

## 5. Temporal split and forecast protocol

| Partition | Inclusive dates | Raw monthly records |
| --- | --- | ---: |
| Training | 2016-01-01 through 2023-12-01 | 96 |
| Final test | 2024-01-01 through 2025-12-01 | 24 |

Split using calendar boundaries, never random sampling. Keep the raw split intact before removing training rows that lack sufficient lag history. Report both raw and usable training counts.

Use expanding-window validation entirely within 2016–2023, initially:

1. Train 2016–2019; forecast all 24 months of 2020–2021.
2. Train 2016–2021; forecast all 24 months of 2022–2023.

Refit preprocessing and models independently in each fold. Select features and hyperparameters from these validation results only, then fit the selected configuration on the full eligible training history.

### Fixed-origin evaluation

- Forecast origin: December 2023.
- Forecast horizon: January 2024 through December 2025.
- Build future calendar features from known dates.
- For recursive lag/rolling features, append each predicted revenue to the forecast history before generating the next month's features.
- Never use actual 2024–2025 revenue, contracts, or contract values to construct predictions.
- Freeze the model configuration and interval method before final scoring. Do not tune against the test results.

This protocol distinguishes a genuine two-year forecast from a retrospective regression using information only available after each month ended.

## 6. Feature engineering

Start with a compact feature set, then compare limited alternatives within temporal validation:

- Month of year; optionally compare sine/cosine month encoding.
- Quarter if it adds validation value beyond month features.
- Elapsed months since the start of the training series.
- Revenue lags at 1, 3, and 12 months.
- Trailing 3- and 12-month revenue means, calculated after shifting revenue by one month.
- Optionally compare shifted rolling variability and explicit August / January–February flags, retaining them only when training-period validation supports the added complexity.

Keep feature names and ordering stable between training and inference. Do not use centred rolling windows or global target statistics.

`active_contracts × avg_contract_value_usd` closely approximates revenue in the supplied data. Same-month values could therefore create misleadingly strong results if they are unavailable at forecast time. Exclude them from the initial model. Adding them later requires a documented known-in-advance source or separately forecast inputs, with that entire process validated inside each training fold.

**Output:** feature definitions, availability assumptions, warm-up policy, and deterministic recursive feature generation.

## 7. Model selection and training

### Proposed algorithm: Random Forest

Use scikit-learn's `RandomForestRegressor` because the dataset is small, the relationships may be nonlinear, preprocessing is modest, and a restrained tuning budget is appropriate. Document the trade-off between explainability, limited data, and tuning time in code and the README. Use feature diagnostics cautiously because lag features are correlated.

Evaluate a small predefined search over `n_estimators`, `max_depth`, `min_samples_leaf`, and `max_features`. Use fixed seeds and score complete recursive validation forecasts rather than ordinary shuffled cross-validation or one-step predictions with observed future lags.

### Required baselines

1. **Seasonal naïve:** repeat the final observed 12-month pattern throughout the 24-month horizon. In the final test, both forecast years use the pattern available by December 2023, not actual 2024 values.
2. **Trend plus seasonality:** fit a simple time-trend and calendar model on each training fold only.

Tree regressors do not extrapolate trends well, which is particularly relevant to Nexova's positive 1%/7% underlying growth. If training-period validation shows systematic underprediction, evaluate a trend component plus Random Forest residual correction as a documented candidate. Fit the trend inside each fold and reconstruct final predictions in USD; Random Forest remains the selected regression algorithm. Do not encode the briefing's future growth cycle as an oracle.

Select the configuration on validation RMSE, with MAE and signed bias as diagnostics. Report baseline comparisons honestly; beating a baseline is a quality goal, not a promised result. Persist the fitted preprocessing/model components, feature configuration, training cutoff, source checksum, and dependency versions.

## 8. Evaluation and required metrics

| Metric | Planned definition and interpretation |
| --- | --- |
| MSE | Mean squared difference between actual and predicted test revenue, in USD²; also provide the explicitly defined revenue-normalised measures below for Laura and Marcos. |
| PSI | Calculate revenue-distribution PSI as an available train-versus-test drift diagnostic; separately mark the requested underlying business-line-mix PSI as unobservable from consolidated-only records. Do not imply revenue PSI measures line mix. |
| Gini | Proposed regression-compatible normalised Gini: cumulative actual revenue ranked by predicted revenue, normalised by the perfect actual-revenue ranking. Document sort direction, deterministic tie handling, and undefined cases. Do not use the classification identity `2 × AUC − 1`. |
| K2 Score | Implement only after the briefing/course supplies its intended definition. If K² normality is confirmed, apply it to residuals and explain the small-sample/time-dependence limitations. |

Also report MAE, RMSE, R², mean signed error with an explicit sign convention, and seasonal-naïve/trend baseline results. R² is supplementary and does not satisfy an unresolved K2 requirement.

### Revenue-normalised error reporting

The briefing asks for MSE both in USD² and as a percentage of average monthly revenue. Dividing MSE by mean revenue leaves units of USD, so it cannot be labelled a percentage. Report:

- `mse_usd2 = mean((actual - predicted)^2)`.
- `normalised_mse_pct = 100 * mse_usd2 / mean(actual)^2`, explicitly labelled **MSE as a percentage of squared mean revenue**.
- `rmse_pct_mean_revenue = 100 * sqrt(mse_usd2) / mean(actual)`, labelled **RMSE as a percentage of average monthly revenue** for business interpretation.

Use the actual mean of the reported evaluation window, record the denominator, and never feed it into model fitting. Confirm this interpretation with the reviewer rather than mislabelling a dimensionally invalid statistic.

### PSI implementation and business-line limitation

- Define PSI as `sum((p_test - p_train) * ln(p_test / p_train))` over shared bins, with an explicit smoothing-and-renormalisation policy.
- For revenue PSI, freeze a small bin count using training data only, use training-derived boundaries with overflow tails, and apply those same bins to test revenue. Report reference/current date ranges and bin proportions.
- Both partitions contain only the label `consolidated`. Categorical label PSI would therefore be zero, but that says nothing about the hidden headhunting/outsourcing/training revenue shares.
- Export `business_line_mix_psi` as unavailable with a machine-readable reason, not a fabricated numeric result. Explain that real monthly component revenue is needed to calculate revenue-share PSI.
- If genuine component data becomes available within scope, calculate training/test revenue shares for the three mutually exclusive service lines and report mix PSI separately, excluding consolidated totals from the component denominator. No additional data acquisition is planned for this milestone.

### Nexova-specific interpretation

Use normalised Gini to describe whether the model correctly ranks high- and low-revenue months. It does not itself distinguish a normal August slowdown from an anomaly. For Laura's use case, discuss August residuals against the model's seasonal expectation and variability band, plus January–February peak errors. Treat unusual residuals as review signals, not validated anomaly classifications: no labelled anomalies are supplied.

Produce accuracy results for the full 24 months and separately for 2024 and 2025. Treat PSI/Gini diagnostics cautiously with such small samples; do not present conventional PSI thresholds as universal pass/fail guarantees.

Explain why low MSE alone is insufficient: it does not establish drift resistance, unbiased seasonal forecasts, useful uncertainty estimates, or improvement over a simple baseline. Gini assesses ordering, not dollar accuracy, and residual normality would not prove forecasting quality.

**Outputs:** `metrics.json`, baseline comparison, metric formulas, and a Nexova-specific interpretation of forecast errors.

## 9. Variability band and visualisation

1. Preselect a nominal interval level, initially 90%.
2. Generate out-of-sample residuals through training-period temporal backtests using the same 24-month recursive forecast procedure.
3. Estimate empirical interval widths from those residuals, pooling horizons initially because there are too few independent forecasts for reliable month-specific calibration.
4. Freeze the interval method before test evaluation. Acknowledge that using model-selection folds for interval estimation can introduce optimism; report the resulting band as approximate, not guaranteed coverage.
5. Plot actual revenue, predicted revenue, and the shaded interval across all 24 test months, with dates, USD units, legend, and a Nexova consolidated-revenue title.
6. Report observed test interval coverage and mean width. Do not calibrate the band using the final test errors.

Do not treat the spread of individual tree predictions as a calibrated prediction interval. If lower bounds are clipped at zero, predeclare the rule and assess coverage using the clipped bounds.

**Outputs:** `forecast_vs_actual.png` and `predictions.csv` containing month, actual revenue, predicted revenue, lower bound, and upper bound.

## 10. Proposed files and runnable interfaces

```text
regression-plan.md
pyproject.toml                         # Root uv project, created only if absent
uv.lock                                # Root forecasting dependency lock
scripts/
    train_sales_forecast.py             # Required training entry point
    README.md                          # Add usage and parameters during implementation
data/pipelines/sales_forecasting/
    __init__.py
    __main__.py                         # CLI orchestration
    README.md
    prepare.py                         # Schema checks and temporal split
    features.py                        # Historical and recursive features
    train.py                           # Backtests, baselines, model selection
    evaluate.py                        # Metrics and interval diagnostics
    visualize.py                       # Actual/predicted chart
tests/pipelines/
    test_sales_preparation.py
    test_sales_features.py
    test_sales_training.py
    test_sales_evaluation.py
docs/sales-forecasting/
    evaluation.md
    evidence/                          # Curated metrics, prediction CSV, plot
```

Proposed commands from the repository root, to implement and verify:

```powershell
uv sync
uv run python scripts/train_sales_forecast.py --data data/raw/nexova_sales.csv --output artifacts/sales-forecasting
uv run pytest tests/pipelines/test_sales_preparation.py tests/pipelines/test_sales_features.py tests/pipelines/test_sales_training.py tests/pipelines/test_sales_evaluation.py -q
git diff --check
```

The required `scripts/train_sales_forecast.py` entry point should delegate to reusable pipeline modules and run the complete load/validate/split/backtest/fit/forecast/evaluate/export flow. Verify its imports work with the exact root-level command above. Document its arguments in `scripts/README.md` and the forecasting README. Separate deterministic forecasting from scoring so the prediction path never receives test target values. Confirm artifact ignore rules; keep fitted binary models out of Git by default and place curated submission evidence under `docs/sales-forecasting/evidence/`.

## 11. Automated testing and validation

| Area | Happy case | Edge case | Failure case |
| --- | --- | --- | --- |
| Loader | Supplied schema selects consolidated history and sorts correctly | Small positive revenue; allowed zero predictor values; valid component rows filtered before monthly uniqueness | Empty/malformed CSV, missing columns, zero/negative/nonfinite target, non-first-of-month dates, duplicate or missing consolidated months |
| Split | 96 training and 24 test months; no overlap | December 2023 remains training; January 2024 remains test; unsorted input | Insufficient or unexpected history is rejected |
| Features | Lags and shifted means use prior observations | Warm-up boundaries and transition from observed to predicted history | Missing required history or invalid feature schema |
| Model/forecast | Seeded run returns 24 finite, ordered monthly predictions | Recursive second-year features use predictions rather than observed 2024 revenue | Unsupported horizon, unfitted model, incompatible persisted metadata |
| Metrics | Hand-computed metric and percentage examples match definitions | Tied/constant predictions, zero PSI bins, zero Gini denominator, unavailable line mix with explicit reason | Length mismatch, empty arrays, nonfinite values, invalid normalisation denominator |
| Outputs | Saved model reproduces predictions; CSV and chart are generated | Declared interval-bound clipping and output-directory handling | Unwritable destination and malformed artifacts yield clear errors |

Explicit leakage tests must prove:

- `max(training_month) < min(test_month)` and date/index sets are disjoint.
- Altering only 2024–2025 target values leaves fitted preprocessing, model selection, interval calibration, and predictions unchanged; evaluation metrics may change.
- Altering future contract columns cannot affect the initial calendar/revenue-only forecasts.
- Validation features never consume later validation actuals during recursive prediction.
- A predictor extreme introduced only in a held-out period cannot change training-fitted imputation/scaling statistics where those components exist.

Use small deterministic test fixtures for algorithmic assertions only; they must never replace the supplied sales dataset for training or reported evaluation. Include an integration check against the real dataset contract. Avoid unit tests whose only assertion is that a fitted model achieves a desired performance threshold.

## 12. Delivery sequence and exit criteria

| Phase | Work | Exit evidence |
| --- | --- | --- |
| 1. Specification | Confirm K2/Gini definitions, PSI limitation, percentage formulas, horizon and environment | Resolved metric contract and updated plan; company briefing already reviewed |
| 2. Preparation | Implement loader, date split, feature generation | Passing happy/edge/failure and leakage tests |
| 3. Modelling | Implement baselines, recursive backtests, limited tuning, final training | Reproducible validation comparison and selected configuration |
| 4. Evaluation | Freeze configuration; forecast and score the final 24 months | Required metrics, supplementary diagnostics, prediction CSV, variability chart |
| 5. Delivery | Write README/evaluation, verify rerun, capture tests and checks | Reproducible commands and requirement-complete evidence |

### Requirement traceability

| Assignment requirement | Planned evidence |
| --- | --- |
| Supplied company dataset and exact schema | Data validator, checksum, Nexova README |
| Training script in `scripts/` | `scripts/train_sales_forecast.py`, documented CLI, integration execution |
| Strictly positive consolidated revenue and complete months | First-of-month, positivity, consolidated filtering, and continuity checks |
| Causal features tied to 1%/7% growth and seasonal cycles | Lag/shifted rolling/calendar features, training-only pattern analysis, seasonal error discussion |
| Handle null/empty values | Explicit source-data failure policy and training-only predictor imputation |
| First eight years / final two years | Calendar split plus 96/24 and no-overlap tests |
| Appropriate scaling | Documented tree-model exemption; training-only scaling if introduced |
| Random Forest or XGBoost with rationale | Random Forest implementation and dataset/explainability/tuning justification |
| MSE, PSI, Gini, K2 | Metric implementation, definitions, tests, and report; K2 remains blocked on clarification |
| Revenue-relative error for Laura and Marcos | USD² MSE, squared-mean-normalised MSE, and RMSE percentage with explicit denominators |
| Business-line mix drift | Documented unobservability; revenue PSI reported separately; no invented 45/35/20 monthly mix |
| Distinguish expected seasonal lows from unusual drops | Gini ranking plus seasonal residual/interval interpretation, without claiming validated anomaly detection |
| Explain limitations of MSE | README and evaluation narrative |
| Predictions, actuals, and variability area | Labelled 2024–2025 chart with empirical interval methodology |
| Unit test under `tests/pipelines/` | Split and leakage suite, expanded to happy/edge/failure coverage |
| `uv` workflow and project branch | Root environment commands and implementation branch |

Before any implementation commit, follow `AGENTS.md` in order: re-read root/scoped context and impacted requirements, run targeted checks and required tests, update `memory-bank/progress.md`, confirm protected paths were not modified without explicit approval, and only then stage intended files. Commit or push only when explicitly requested.

### Final acceptance

- The briefing requirements are implemented and the remaining K2/metric-definition decisions are resolved.
- The actual Nexova dataset passes the documented validation contract.
- Training, model selection, feature generation, and interval calibration exclude final test outcomes.
- All required metrics and baseline results are reported without hiding underperformance; percentage formulas and the unobservable business-line-mix PSI are clearly explained.
- The two-year plot includes actuals, predictions, and an honestly described variability band.
- Tests pass, commands reproduce the saved outputs, and remaining limitations are documented.

Primary risks are limited monthly training data, tree-model trend extrapolation, recursive error accumulation, uncertain future predictor availability, and imprecise uncertainty/drift estimates from a 24-month holdout. These must be assessed through the planned validation rather than resolved by tuning on the final test set.
