"""Dataset loading, validation and the chronological train/test split.

The supplied file ``data/raw/nexova_sales.csv`` is the single source of truth.
Rows are consolidated monthly revenue; component business-line rows are
validated and then excluded from modelling.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

REQUIRED_COLUMNS: tuple[str, ...] = (
    "month",
    "revenue_usd",
    "active_contracts",
    "avg_contract_value_usd",
    "business_line",
)

BUSINESS_LINES: tuple[str, ...] = (
    "headhunting",
    "outsourcing",
    "training",
    "consolidated",
)

TRAIN_START = pd.Timestamp("2016-01-01")
TRAIN_END = pd.Timestamp("2023-12-01")
TEST_START = pd.Timestamp("2024-01-01")
TEST_END = pd.Timestamp("2025-12-01")

EXPECTED_RAW_TRAIN_MONTHS = 96
EXPECTED_RAW_TEST_MONTHS = 24


class SalesDataError(ValueError):
    """Raised when the supplied sales data violates the modelling contract."""


@dataclass(frozen=True)
class DataQualityReport:
    """Summary of what the validator accepted and discarded."""

    rows_read: int
    consolidated_rows: int
    excluded_line_rows: int
    business_lines: dict[str, int] = field(default_factory=dict)
    start: str = ""
    end: str = ""
    source_checksum: str | None = None

    def as_dict(self) -> dict:
        return {
            "rows_read": self.rows_read,
            "consolidated_rows": self.consolidated_rows,
            "excluded_line_rows": self.excluded_line_rows,
            "business_lines": dict(self.business_lines),
            "start": self.start,
            "end": self.end,
            "source_checksum": self.source_checksum,
        }


@dataclass(frozen=True)
class PreparedSalesData:
    """Validated, consolidated, sorted monthly frame plus its quality report."""

    frame: pd.DataFrame
    report: DataQualityReport

    def __len__(self) -> int:
        return len(self.frame)


def source_checksum(path: str | Path) -> str:
    """Return the SHA-256 checksum of the raw source file."""

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_columns(columns: list[str]) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in columns]
    unexpected = [c for c in columns if c not in REQUIRED_COLUMNS]
    if missing:
        raise SalesDataError(f"Missing required columns: {missing}")
    if unexpected:
        raise SalesDataError(f"Unexpected columns: {unexpected}")


def _to_month_index(months: pd.Series) -> pd.DatetimeIndex:
    try:
        parsed = pd.to_datetime(months, errors="raise")
    except (ValueError, TypeError) as exc:  # pragma: no cover - message passthrough
        raise SalesDataError(f"Invalid month values: {exc}") from exc

    parsed = pd.DatetimeIndex(parsed)
    if parsed.isna().any():
        raise SalesDataError("Missing month values are not allowed")
    if (parsed.day != 1).any():
        offending = parsed[parsed.day != 1]
        raise SalesDataError(
            "Every month must be the first day of the month; "
            f"offending values: {[str(x.date()) for x in offending[:5]]}"
        )
    return parsed


def _validate_continuity(index: pd.DatetimeIndex) -> None:
    if not index.is_monotonic_increasing:
        raise SalesDataError("Monthly observations must be sorted in ascending order")
    if not index.is_unique:
        duplicates = index[index.duplicated()].unique()
        raise SalesDataError(
            f"Duplicate consolidated months: {[str(x.date()) for x in duplicates[:5]]}"
        )

    expected = pd.date_range(start=index.min(), end=index.max(), freq="MS")
    if len(expected) != len(index) or not expected.equals(index):
        missing = expected.difference(index)
        raise SalesDataError(
            "Consolidated monthly history is not continuous; "
            f"missing months: {[str(x.date()) for x in missing[:12]]}"
        )


def _coerce_numeric(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    for column in ("revenue_usd", "avg_contract_value_usd"):
        try:
            out[column] = pd.to_numeric(out[column], errors="raise")
        except (ValueError, TypeError) as exc:
            raise SalesDataError(f"Column {column!r} must be numeric: {exc}") from exc
    try:
        out["active_contracts"] = pd.to_numeric(out["active_contracts"], errors="raise")
    except (ValueError, TypeError) as exc:
        raise SalesDataError(f"Column 'active_contracts' must be numeric: {exc}") from exc

    revenue = out["revenue_usd"].to_numpy(dtype=float)
    if not np.isfinite(revenue).all():
        raise SalesDataError("revenue_usd contains non-finite values")
    if (revenue <= 0).any():
        raise SalesDataError("revenue_usd must be strictly positive")

    contracts = out["active_contracts"].to_numpy(dtype=float)
    if not np.isfinite(contracts).all():
        raise SalesDataError("active_contracts contains non-finite values")
    if (contracts < 0).any():
        raise SalesDataError("active_contracts must be non-negative")
    if not np.allclose(contracts, np.round(contracts), atol=0.0):
        raise SalesDataError("active_contracts must be integral")

    avg_value = out["avg_contract_value_usd"].to_numpy(dtype=float)
    if not np.isfinite(avg_value).all():
        raise SalesDataError("avg_contract_value_usd contains non-finite values")
    if (avg_value < 0).any():
        raise SalesDataError("avg_contract_value_usd must be non-negative")
    return out


def validate_sales_frame(
    frame: pd.DataFrame,
    *,
    expected_start: pd.Timestamp | None = None,
    expected_end: pd.Timestamp | None = None,
    source_checksum_value: str | None = None,
) -> PreparedSalesData:
    """Validate a raw sales frame and return consolidated monthly history.

    ``expected_start`` / ``expected_end`` optionally pin the accepted range
    (the CLI pins the assignment's 2016-01 / 2025-12 boundaries). When omitted,
    continuity is still enforced between the observed first and last month.
    """

    if frame is None or len(frame) == 0:
        raise SalesDataError("Sales data is empty")

    _require_columns(list(frame.columns))

    rows_read = len(frame)
    working = frame.copy()
    working["month"] = _to_month_index(working["month"])

    lines = working["business_line"]
    if lines.isna().any():
        raise SalesDataError("business_line contains missing values")
    unknown = sorted(set(lines) - set(BUSINESS_LINES))
    if unknown:
        raise SalesDataError(
            f"Unknown business_line labels: {unknown}; expected one of {list(BUSINESS_LINES)}"
        )

    working = _coerce_numeric(working)

    consolidated = working[working["business_line"] == "consolidated"].copy()
    if consolidated.empty:
        raise SalesDataError("No consolidated rows found; cannot model revenue")

    consolidated = consolidated.set_index("month").sort_index()
    _validate_continuity(consolidated.index)

    if expected_start is not None and consolidated.index.min() != pd.Timestamp(expected_start):
        raise SalesDataError(
            f"Unexpected start month {consolidated.index.min().date()}; "
            f"expected {pd.Timestamp(expected_start).date()}"
        )
    if expected_end is not None and consolidated.index.max() != pd.Timestamp(expected_end):
        raise SalesDataError(
            f"Unexpected end month {consolidated.index.max().date()}; "
            f"expected {pd.Timestamp(expected_end).date()}"
        )

    excluded = rows_read - len(consolidated)
    line_counts = {str(k): int(v) for k, v in working["business_line"].value_counts().items()}
    report = DataQualityReport(
        rows_read=rows_read,
        consolidated_rows=len(consolidated),
        excluded_line_rows=excluded,
        business_lines=line_counts,
        start=str(consolidated.index.min().date()),
        end=str(consolidated.index.max().date()),
        source_checksum=source_checksum_value,
    )
    return PreparedSalesData(frame=consolidated, report=report)


def load_sales_csv(
    path: str | Path,
    *,
    expected_start: pd.Timestamp | None = None,
    expected_end: pd.Timestamp | None = None,
) -> PreparedSalesData:
    """Load and validate the raw Nexova sales CSV."""

    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"Sales CSV not found: {csv_path}")

    try:
        raw = pd.read_csv(csv_path)
    except (pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
        raise SalesDataError(f"Could not parse sales CSV: {exc}") from exc

    prepared = validate_sales_frame(
        raw,
        expected_start=expected_start,
        expected_end=expected_end,
        source_checksum_value=source_checksum(csv_path),
    )
    return prepared


def split_train_test(
    frame: pd.DataFrame,
    *,
    train_end: pd.Timestamp = TRAIN_END,
    test_start: pd.Timestamp = TEST_START,
    test_end: pd.Timestamp = TEST_END,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Chronologically split consolidated history into train and test frames."""

    train = frame.loc[frame.index <= pd.Timestamp(train_end)].copy()
    test = frame.loc[
        (frame.index >= pd.Timestamp(test_start)) & (frame.index <= pd.Timestamp(test_end))
    ].copy()

    if train.empty:
        raise SalesDataError("Training partition is empty")
    if test.empty:
        raise SalesDataError("Test partition is empty")
    if train.index.max() >= test.index.min():
        raise SalesDataError("Training and test partitions overlap or are out of order")

    return train, test
