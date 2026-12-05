"""Typed read-only inventory tool tests.

Covers the same contract guarantees as the incident tool: typed input/output,
read-only access to the real inventory manager, an explicit numeric deadline,
and discriminated honest failure outcomes.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from services.support_agent.tools import inventory
from services.support_agent.tools.inventory import (
    SAFE_RECORD_FIELDS,
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_INVALID_RESPONSE,
    TOOL_NOT_FOUND,
    TOOL_TIMEOUT,
    TOOL_UNAUTHORIZED,
    TOOL_UNAVAILABLE,
    InventoryQuery,
    InventoryToolError,
    lookup_inventory,
    tool_deadline,
)


def _product(**overrides):
    values = {
        "id": 3,
        "name": "Ergonomic mouse",
        "sku": "NXV-PER-001",
        "category": "onboarding_equipment",
        "office": "Valencia",
        "programme_id": 3,
        "min_stock": 10,
        "current_stock": 30,
        "internal_note": "must never leak",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_lookup_by_name_returns_found_record() -> None:
    result = lookup_inventory(
        InventoryQuery(name="Ergonomic mouse"),
        reader=lambda query: [_product()],
    )

    assert result.outcome == TOOL_FOUND
    record = result.records[0]
    assert record["name"] == "Ergonomic mouse"
    assert record["sku"] == "NXV-PER-001"
    assert record["current_stock"] == 30
    assert record["min_stock"] == 10


def test_result_exposes_only_safe_fields() -> None:
    result = lookup_inventory(
        InventoryQuery(sku="NXV-PER-001"), reader=lambda query: [_product()]
    )

    assert "internal_note" not in SAFE_RECORD_FIELDS
    assert "internal_note" not in result.records[0]
    assert "must never leak" not in str(result.to_trace())


def test_lookup_by_filters_maps_every_filter() -> None:
    captured = {}

    def reader(query):
        captured["query"] = query
        return [_product()]

    result = lookup_inventory(
        {
            "name": "mouse",
            "category": "onboarding_equipment",
            "office": "valencia",
        },
        reader=reader,
    )

    assert result.outcome == TOOL_FOUND
    assert captured["query"].office == "Valencia"
    assert captured["query"].category == "onboarding_equipment"
    assert captured["query"].name == "mouse"


def test_unknown_sku_is_not_found_not_guessed() -> None:
    result = lookup_inventory(
        InventoryQuery(sku="NXV-NOPE"), reader=lambda query: []
    )

    assert result.outcome == TOOL_NOT_FOUND
    assert result.records == []


def test_name_with_no_matches_is_empty() -> None:
    result = lookup_inventory(
        InventoryQuery(name="unicorn"), reader=lambda query: []
    )

    assert result.outcome == TOOL_EMPTY
    assert result.records == []


@pytest.mark.parametrize(
    "query",
    [
        InventoryQuery(),
        InventoryQuery(category="teleporters"),
        InventoryQuery(office="Mars"),
        InventoryQuery(product_id=-1),
    ],
)
def test_invalid_query_is_rejected_without_calling_reader(query) -> None:
    called = {"value": False}

    def reader(_query):  # pragma: no cover
        called["value"] = True
        return []

    result = lookup_inventory(query, reader=reader)

    assert result.outcome == TOOL_INVALID_RESPONSE
    assert called["value"] is False


def test_deadline_bounds_a_slow_reader() -> None:
    def slow_reader(_query):
        time.sleep(0.4)
        return [_product()]

    started = time.monotonic()
    result = lookup_inventory(
        InventoryQuery(name="mouse"), reader=slow_reader, deadline=0.05
    )
    elapsed = time.monotonic() - started

    assert result.outcome == TOOL_TIMEOUT
    assert elapsed < 0.3
    assert "deadline" in (result.error or "")


def test_reader_errors_map_to_unavailable() -> None:
    def reader(_query):
        raise RuntimeError("database is down")

    result = lookup_inventory(InventoryQuery(name="mouse"), reader=reader)

    assert result.outcome == TOOL_UNAVAILABLE
    assert "database is down" in (result.error or "")


def test_transport_authorization_error_maps_to_unauthorized() -> None:
    def reader(_query):
        raise InventoryToolError(TOOL_UNAUTHORIZED, "401 from inventory service")

    result = lookup_inventory(InventoryQuery(name="mouse"), reader=reader)

    assert result.outcome == TOOL_UNAUTHORIZED


def test_default_deadline_is_five_seconds(monkeypatch) -> None:
    monkeypatch.delenv(inventory.DEADLINE_ENV, raising=False)

    assert inventory.DEFAULT_TOOL_DEADLINE == 5.0
    assert tool_deadline() == 5.0


def test_deadline_is_configurable_and_falls_back_on_bad_values(monkeypatch) -> None:
    monkeypatch.setenv(inventory.DEADLINE_ENV, "2.5")
    assert tool_deadline() == 2.5

    monkeypatch.setenv(inventory.DEADLINE_ENV, "not-a-number")
    assert tool_deadline() == inventory.DEFAULT_TOOL_DEADLINE


@pytest.mark.parametrize(
    ("query", "record", "expected"),
    [
        (InventoryQuery(name="mouse"), _product(), True),
        (InventoryQuery(name="MOUSE"), _product(), True),
        (InventoryQuery(name="keyboard"), _product(), False),
        (InventoryQuery(sku="nxv-per-001"), _product(), True),
        (InventoryQuery(sku="NXV-OTHER"), _product(), False),
        (InventoryQuery(office="Miami"), _product(), False),
        (InventoryQuery(category="training_kit"), _product(), False),
    ],
)
def test_record_matching(query, record, expected) -> None:
    assert inventory._matches(inventory._record(record), query) is expected
