# `scripts` folder

This folder contains **helper scripts** for the monorepo: development automation, maintenance utilities, repetitive tasks (setup, lint, migrations, data generation, etc.), and internal tooling.

- **Main purpose**: group support tools that do not belong to a specific app, agent, or pipeline but make the team’s work easier.
- **Recommendation**: document each script (what it does, parameters, requirements, usage examples) and keep them reproducible (and safe) across environments.

> _Spanish version: [README.es.md](./README.es.md)._

## `nightly_export.py`

Standalone nightly telemetry job (ticket DEV-53). For the previous UTC calendar
day it:

1. exports `telemetry_events` rows to `data/raw/telemetry_YYYY-MM-DD.csv`
   (only when the file does not exist yet — the CSV is an audit backup, the ETL
   reads from the database);
2. triggers the weekly ETL pipeline as a subprocess
   (`python data/pipelines/pipeline.py`);
3. records the execution in `reporting.job_runs` with the state machine
   `pending → processing → completed | failed`. The `processing` status is the
   distributed lock (a second simultaneous instance aborts silently) and a
   `completed` row for the same `(job_name, target_date)` makes the run
   idempotent.

Usage (from the repository root):

```bash
python scripts/nightly_export.py
TARGET_DATE=2026-10-25 python scripts/nightly_export.py   # backfill a date
```

`TARGET_DATE=YYYY-MM-DD` overrides the target date for testing. The script is
an independent process — it never runs inside the FastAPI app.

**Trigger:** the `nightly-scheduler` Docker compose service runs
`scripts/nightly-crontab` under supercronic with the cron expression
`0 3 * * *` (daily 03:00 UTC). Logs stream to
`docker compose logs nightly-scheduler`.

## `seed_incidents.py`

Seeds the centralized incident manager (`/api/incidents`) from the
incidents-file-analyzer CSV export. It applies the CIM briefing's
transformations before insert (status/category maps, `description` → `title`,
`date` → midnight UTC) and assigns `origin="customer"` and `branch="central"`
to every seeded row.

```bash
python scripts/seed_incidents.py            # insert into DATABASE_URL
python scripts/seed_incidents.py --dry-run  # validate/transform only, no DB
python scripts/seed_incidents.py path/to.csv
```

- **Validation:** reuses `packages.shared.incidents`, so invalid rows are never
  inserted and are printed at the end.
- **Idempotency:** the CSV `ticket_id` is stored in the internal
  `incident_seed_refs` table; running the script twice inserts nothing new.
- **Expected totals:** 96 valid rows → `open 27`, `resolved 56`,
  `discarded 13`; `technical_failure 49`, `process_error 35`,
  `client_complaint 12`.

## `train_sales_forecast.py`

Trains and evaluates the Nexova monthly consolidated-revenue forecaster
(Random Forest regression). It validates `data/raw/nexova_sales.csv`, splits the
first 8 years (2016–2023) from the final 2 (2024–2025), runs expanding-window
24-month backtests, selects a configuration, then produces a recursive
fixed-origin forecast for the test window.

```bash
uv sync
uv run python scripts/train_sales_forecast.py \
  --data data/raw/nexova_sales.csv \
  --output artifacts/sales-forecasting
```

- **Arguments:** `--data`, `--output`, `--horizon` (default 24), `--no-plot`.
- **Outputs:** `metrics.json`, `predictions.csv`, `forecast_vs_actual.png`, and
  `model.joblib` under the output directory (git-ignored; curated evidence is in
  `docs/sales-forecasting/evidence/`).
- **Tests:** `uv run pytest tests/pipelines/test_sales_*.py -q`.
- **Details:** see `data/pipelines/sales_forecasting/README.md` and
  `docs/sales-forecasting/evaluation.md`.

## `evaluate_sales_forecast.py`

Runs the formal technical evaluation of the trained forecaster: leakage-safe
growing-window temporal cross-validation (`TimeSeriesSplit`, 5 folds) over the
2016–2023 training partition, a training-vs-validation learning curve, MAE and
RMSE across folds (mean ± standard deviation), and an over/under/good-fit
diagnosis with a specific corrective action.

```bash
uv sync
uv run python scripts/evaluate_sales_forecast.py \
  --data data/raw/nexova_sales.csv \
  --output data/eval
```

- **Arguments:** `--data`, `--output` (default `data/eval`), `--folds` (default 5),
  `--test-size` (default 12), `--no-plot`.
- **Outputs:** `data/eval/learning_curve.png`, `data/eval/cv_results.json`, and
  `data/eval/evaluation_report.md`.
- **Tests:** `uv run pytest tests/pipelines/test_sales_cross_validation.py -q`.
- **Details:** see `data/pipelines/sales_forecasting/diagnostics.py` and the
  generated report.

## `run_rfp_approval_e2e.py`

Reproducible Milestone 9 Part 3 acceptance path: runs the real Part 1 intake
graph, Part 2 response graph, and Part 3 approval graph with a scripted fake
LLM against in-memory SQLite and `MemorySaver`. It approves `capacitacion`
first while `seleccion` remains interrupted, then `seleccion`, and asserts the
ticket reaches `done` with the EUR final document and trace.

```bash
cd backrooms/services
PYTHONPATH="../.." uv run python ../../scripts/run_rfp_approval_e2e.py
```

- **Outputs:** the final document and a JSON summary; captured evidence lives in
  `docs/rfp-approval/evidence/e2e-output.txt`.
- **Tests:** `uv run pytest rfp/tests/test_rfp_approval_*.py -q`.
- **Details:** see `data/pipelines/rfp_approval/README.md` and
  `docs/rfp-approval/design.md`.

## `seed_rfp_approvers.py`

Seeds the four BRIEFING Part 3 approval identities in the local TinyDB:
Javier Almeida (`seleccion`), Elena Vargas (`capacitacion`), Roberto Díaz
(`soporte`), and Marcos Ibáñez (fixed arbiter). Idempotent; passwords come from
`RFP_APPROVER_SEED_PASSWORD` or a generated dev password that is printed once.
Never commit the generated credentials or a modified `suppliers_db.json`.

```bash
cd backrooms/services
uv run python ../../scripts/seed_rfp_approvers.py --dry-run
uv run python ../../scripts/seed_rfp_approvers.py
```
