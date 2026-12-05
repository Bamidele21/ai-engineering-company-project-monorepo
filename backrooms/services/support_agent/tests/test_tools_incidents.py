"""Typed read-only incident tool tests (Sprint 2).

Covers the four contract guarantees: a typed input/output, read-only access to
the existing incident manager, an explicit numeric deadline, and a discriminated
failure outcome that never fabricates a status.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from services.support_agent.tools import incidents
from services.support_agent.tools.incidents import (
    SAFE_RECORD_FIELDS,
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_INVALID_RESPONSE,
    TOOL_NOT_FOUND,
    TOOL_TIMEOUT,
    TOOL_UNAUTHORIZED,
    TOOL_UNAVAILABLE,
    IncidentQuery,
    IncidentToolError,
    lookup_incident,
    tool_deadline,
)

UUID = "3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b"


def _incident(**overrides):
    values = {
        "id": UUID,
        "title": "ATS is unreachable",
        "description": "Sensitive customer narrative that must not leak.",
        "status": "open",
        "category": "technical_failure",
        "origin": "customer",
        "branch": "central",
        "created_at": "2026-12-01T08:00:00+00:00",
        "updated_at": "2026-12-01T09:00:00+00:00",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_lookup_by_uuid_returns_found_record() -> None:
    result = lookup_incident(
        IncidentQuery(incident_id=UUID), reader=lambda query: _incident()
    )

    assert result.outcome == TOOL_FOUND
    record = result.records[0]
    assert record["id"] == UUID
    assert record["status"] == "open"
    assert record["category"] == "technical_failure"
    assert record["origin"] == "customer"
    assert record["branch"] == "central"


def test_lookup_by_filters_maps_every_filter() -> None:
    captured = {}

    def reader(query):
        captured["filters"] = query.filters
        return [_incident(status="open", category="sla_breach")]

    result = lookup_incident(
        {
            "status": "open",
            "origin": "customer",
            "branch": "central",
            "category": "sla_breach",
        },
        reader=reader,
    )

    assert result.outcome == TOOL_FOUND
    assert captured["filters"] == {
        "status": "open",
        "origin": "customer",
        "branch": "central",
        "category": "sla_breach",
    }


def test_lookup_by_filters_with_no_matches_is_empty() -> None:
    result = lookup_incident(
        {"status": "resolved"}, reader=lambda query: []
    )

    assert result.outcome == TOOL_EMPTY
    assert result.records == []


def test_lookup_missing_uuid_is_not_found_not_guessed() -> None:
    result = lookup_incident(
        IncidentQuery(incident_id=UUID), reader=lambda query: None
    )

    assert result.outcome == TOOL_NOT_FOUND
    assert result.records == []


def test_result_never_exposes_title_or_description() -> None:
    result = lookup_incident(
        IncidentQuery(incident_id=UUID), reader=lambda query: _incident()
    )

    assert "title" not in SAFE_RECORD_FIELDS
    assert "description" not in SAFE_RECORD_FIELDS
    assert "title" not in result.records[0]
    assert "description" not in result.records[0]
    assert "Sensitive" not in str(result.to_trace())


@pytest.mark.parametrize(
    "query",
    [
        IncidentQuery(),
        IncidentQuery(incident_id="not-a-uuid"),
        IncidentQuery(status="exploded"),
        IncidentQuery(category="not_a_category"),
    ],
)
def test_invalid_query_is_rejected_without_calling_reader(query) -> None:
    called = {"value": False}

    def reader(_query):  # pragma: no cover
        called["value"] = True
        return []

    result = lookup_incident(query, reader=reader)

    assert result.outcome == TOOL_INVALID_RESPONSE
    assert called["value"] is False


def test_deadline_bounds_a_slow_reader() -> None:
    def slow_reader(_query):
        time.sleep(0.4)
        return _incident()

    started = time.monotonic()
    result = lookup_incident(
        IncidentQuery(incident_id=UUID), reader=slow_reader, deadline=0.05
    )
    elapsed = time.monotonic() - started

    assert result.outcome == TOOL_TIMEOUT
    assert elapsed < 0.3
    assert "deadline" in (result.error or "")


def test_reader_errors_map_to_unavailable() -> None:
    def reader(_query):
        raise RuntimeError("database is down")

    result = lookup_incident(IncidentQuery(incident_id=UUID), reader=reader)

    assert result.outcome == TOOL_UNAVAILABLE
    assert "database is down" in (result.error or "")


def test_transport_authorization_error_maps_to_unauthorized() -> None:
    def reader(_query):
        raise IncidentToolError(TOOL_UNAUTHORIZED, "401 from incident service")

    result = lookup_incident(IncidentQuery(incident_id=UUID), reader=reader)

    assert result.outcome == TOOL_UNAUTHORIZED


def test_default_deadline_is_five_seconds(monkeypatch) -> None:
    monkeypatch.delenv(incidents.DEADLINE_ENV, raising=False)

    assert incidents.DEFAULT_TOOL_DEADLINE == 5.0
    assert tool_deadline() == 5.0


def test_deadline_is_configurable_and_falls_back_on_bad_values(monkeypatch) -> None:
    monkeypatch.setenv(incidents.DEADLINE_ENV, "2.5")
    assert tool_deadline() == 2.5

    monkeypatch.setenv(incidents.DEADLINE_ENV, "not-a-number")
    assert tool_deadline() == incidents.DEFAULT_TOOL_DEADLINE
