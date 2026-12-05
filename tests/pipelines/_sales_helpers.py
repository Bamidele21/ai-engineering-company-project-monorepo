"""Shared deterministic fixtures for the sales-forecasting tests.

Synthetic series are for algorithmic assertions only; the pipeline integration
tests always load the real ``data/raw/nexova_sales.csv``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def monthly_index(start: str = "2016-01-01", n: int = 120) -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n, freq="MS", name="month")


def make_series_frame(
    start: str = "2016-01-01",
    n: int = 120,
    *,
    base: float = 800_000.0,
    annual_growth: float = 0.04,
    seasonal: bool = True,
) -> pd.DataFrame:
    index = monthly_index(start, n)
    growth = (1.0 + annual_growth) ** (np.arange(n) / 12.0)
    factor = np.ones(n)
    if seasonal:
        months = index.month.to_numpy()
        factor[months == 8] = 0.80
        factor[(months == 1) | (months == 2)] = 1.17
        other = ~np.isin(months, [1, 2, 8])
        factor[other] = 1.0 + 0.02 * np.sin(np.arange(n)[other])
    revenue = base * growth * factor
    return pd.DataFrame({"revenue_usd": revenue}, index=index)


def make_raw_frame(
    start: str = "2016-01-01",
    n: int = 120,
    *,
    business_line: str = "consolidated",
    **kwargs,
) -> pd.DataFrame:
    frame = make_series_frame(start, n, **kwargs).reset_index()
    frame["active_contracts"] = np.arange(n) + 100
    frame["avg_contract_value_usd"] = 3500.0
    frame["business_line"] = business_line
    return frame[
        [
            "month",
            "revenue_usd",
            "active_contracts",
            "avg_contract_value_usd",
            "business_line",
        ]
    ]


def make_series(start: str = "2016-01-01", n: int = 120, **kwargs) -> pd.Series:
    return make_series_frame(start, n, **kwargs)["revenue_usd"]
