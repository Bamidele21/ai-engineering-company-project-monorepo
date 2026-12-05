"""Tests for loading, validating and chronologically splitting sales data."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines.sales_forecasting import prepare
from tests.pipelines._sales_helpers import make_raw_frame


def _full_raw() -> pd.DataFrame:
    return make_raw_frame("2016-01-01", 120)


# --------------------------------------------------------------------------- #
# Happy paths
# --------------------------------------------------------------------------- #


def test_validate_full_history_selects_consolidated_and_splits_96_24():
    prepared = prepare.validate_sales_frame(
        _full_raw(),
        expected_start=prepare.TRAIN_START,
        expected_end=prepare.TEST_END,
    )
    assert len(prepared.frame) == 120
    assert prepared.report.consolidated_rows == 120
    assert prepared.report.excluded_line_rows == 0
    assert prepared.frame.index.min() == prepare.TRAIN_START
    assert prepared.frame.index.max() == prepare.TEST_END

    train, test = prepare.split_train_test(prepared.frame)
    assert len(train) == 96
    assert len(test) == 24
    assert train.index.max() < test.index.min()
    assert len(train.index.intersection(test.index)) == 0


def test_component_rows_are_filtered_before_monthly_uniqueness():
    consolidated = make_raw_frame("2016-01-01", 120)
    components = make_raw_frame("2016-01-01", 12, business_line="headhunting")
    components["revenue_usd"] = 100.0
    combined = pd.concat([consolidated, components], ignore_index=True)
    # Shuffle so ordering is not accidentally kind to us.
    combined = combined.sample(frac=1.0, random_state=42).reset_index(drop=True)

    prepared = prepare.validate_sales_frame(
        combined,
        expected_start=prepare.TRAIN_START,
        expected_end=prepare.TEST_END,
    )
    assert len(prepared.frame) == 120
    assert prepared.report.rows_read == 132
    assert prepared.report.excluded_line_rows == 12
    assert prepared.report.business_lines["headhunting"] == 12
    assert prepared.frame.index.is_monotonic_increasing


# --------------------------------------------------------------------------- #
# Edge cases
# --------------------------------------------------------------------------- #


def test_small_positive_revenue_and_zero_predictors_are_allowed():
    raw = make_raw_frame("2020-01-01", 14, base=0.01, annual_growth=0.0, seasonal=False)
    raw["active_contracts"] = 0
    raw["avg_contract_value_usd"] = 0.0
    prepared = prepare.validate_sales_frame(raw)
    assert len(prepared.frame) == 14
    assert (prepared.frame["revenue_usd"] > 0).all()


def test_unsorted_input_is_sorted_by_month():
    raw = make_raw_frame("2020-01-01", 14).sample(frac=1.0, random_state=7)
    prepared = prepare.validate_sales_frame(raw)
    assert prepared.frame.index.is_monotonic_increasing
    assert list(prepared.frame.index) == sorted(prepared.frame.index)


def test_source_checksum_is_stable_and_sha256():
    csv_path = REPO_ROOT / "data" / "raw" / "nexova_sales.csv"
    first = prepare.source_checksum(csv_path)
    second = prepare.source_checksum(csv_path)
    assert first == second
    assert len(first) == 64
    int(first, 16)  # valid hex


def test_real_dataset_matches_the_contract():
    csv_path = REPO_ROOT / "data" / "raw" / "nexova_sales.csv"
    prepared = prepare.load_sales_csv(
        csv_path,
        expected_start=prepare.TRAIN_START,
        expected_end=prepare.TEST_END,
    )
    assert prepared.report.consolidated_rows == 120
    assert prepared.report.source_checksum is not None
    train, test = prepare.split_train_test(prepared.frame)
    assert len(train) == prepare.EXPECTED_RAW_TRAIN_MONTHS
    assert len(test) == prepare.EXPECTED_RAW_TEST_MONTHS
    assert (prepared.frame["revenue_usd"] > 0).all()


# --------------------------------------------------------------------------- #
# Failure cases
# --------------------------------------------------------------------------- #


def test_empty_frame_is_rejected():
    with pytest.raises(prepare.SalesDataError, match="empty"):
        prepare.validate_sales_frame(_full_raw().iloc[0:0])


def test_missing_required_column_is_rejected():
    raw = _full_raw().drop(columns=["revenue_usd"])
    with pytest.raises(prepare.SalesDataError, match="Missing required columns"):
        prepare.validate_sales_frame(raw)


def test_unexpected_column_is_rejected():
    raw = _full_raw()
    raw["mystery"] = 1
    with pytest.raises(prepare.SalesDataError, match="Unexpected columns"):
        prepare.validate_sales_frame(raw)


@pytest.mark.parametrize("bad_value", [0.0, -10.0, np.inf, np.nan])
def test_non_positive_or_non_finite_revenue_is_rejected(bad_value):
    raw = _full_raw()
    raw.loc[5, "revenue_usd"] = bad_value
    with pytest.raises(prepare.SalesDataError):
        prepare.validate_sales_frame(raw)


def test_non_first_of_month_date_is_rejected():
    raw = _full_raw()
    raw.loc[3, "month"] = "2016-04-15"
    with pytest.raises(prepare.SalesDataError, match="first day of the month"):
        prepare.validate_sales_frame(raw)


def test_duplicate_consolidated_month_is_rejected():
    raw = _full_raw()
    raw.loc[4, "month"] = raw.loc[3, "month"]
    with pytest.raises(prepare.SalesDataError, match="Duplicate"):
        prepare.validate_sales_frame(raw)


def test_missing_month_is_rejected():
    raw = _full_raw().drop(index=10).reset_index(drop=True)
    with pytest.raises(prepare.SalesDataError, match="not continuous|Missing"):
        prepare.validate_sales_frame(raw)


def test_unknown_business_line_is_rejected():
    raw = _full_raw()
    raw.loc[0, "business_line"] = "consulting"
    with pytest.raises(prepare.SalesDataError, match="Unknown business_line"):
        prepare.validate_sales_frame(raw)


def test_absent_consolidated_history_is_rejected():
    raw = make_raw_frame("2016-01-01", 24, business_line="outsourcing")
    with pytest.raises(prepare.SalesDataError, match="No consolidated rows"):
        prepare.validate_sales_frame(raw)


def test_non_integral_contract_count_is_rejected():
    raw = _full_raw()
    raw["active_contracts"] = raw["active_contracts"].astype(float)
    raw.loc[0, "active_contracts"] = 12.5
    with pytest.raises(prepare.SalesDataError, match="integral"):
        prepare.validate_sales_frame(raw)


def test_unexpected_date_range_is_rejected():
    raw = make_raw_frame("2017-01-01", 12)
    with pytest.raises(prepare.SalesDataError, match="Unexpected start month"):
        prepare.validate_sales_frame(
            raw,
            expected_start=prepare.TRAIN_START,
            expected_end=prepare.TEST_END,
        )


def test_overlapping_split_is_rejected():
    prepared = prepare.validate_sales_frame(_full_raw())
    with pytest.raises(prepare.SalesDataError, match="overlap"):
        prepare.split_train_test(
            prepared.frame,
            train_end=pd.Timestamp("2024-01-01"),
            test_start=pd.Timestamp("2024-01-01"),
            test_end=pd.Timestamp("2025-12-01"),
        )
