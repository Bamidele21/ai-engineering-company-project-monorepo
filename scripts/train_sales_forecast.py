"""Nexova monthly sales forecasting entry point.

Usage (from the repository root)::

    uv run python scripts/train_sales_forecast.py \
        --data data/raw/nexova_sales.csv \
        --output artifacts/sales-forecasting

The heavy lifting lives in ``data.pipelines.sales_forecasting``.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
