"""Nexova sales-forecast technical-evaluation entry point.

Usage (from the repository root)::

    uv run python scripts/evaluate_sales_forecast.py \
        --data data/raw/nexova_sales.csv \
        --output data/eval

Runs leakage-safe temporal cross-validation over the training partition, writes a
learning curve, ``cv_results.json`` and the technical ``evaluation_report.md``.
The logic lives in ``data.pipelines.sales_forecasting.diagnostics``.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting.diagnostics import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
