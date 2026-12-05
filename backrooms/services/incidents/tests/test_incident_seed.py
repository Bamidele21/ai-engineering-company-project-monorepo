"""Seed script behaviour: happy path, idempotency, and failure cases."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from scripts.seed_incidents import DEFAULT_CSV, seed_incidents
from services.incidents.models import Incident
from services.incidents.service import get_summary


def _incident_count(engine) -> int:
	with Session(engine) as session:
		return len(session.exec(select(Incident)).all())


def test_seed_inserts_the_briefing_expected_totals(incidents_engine) -> None:
	result = seed_incidents(incidents_engine)

	assert result["total"] == 100
	assert result["inserted"] == 96
	assert result["skipped"] == 0
	assert len(result["invalid"]) == 4
	assert _incident_count(incidents_engine) == 96

	with Session(incidents_engine) as session:
		summary = get_summary(session)

	assert summary.total == 96
	assert summary.by_status == {
		"open": 27,
		"in_progress": 0,
		"resolved": 56,
		"discarded": 13,
	}
	assert summary.by_category["technical_failure"] == 49
	assert summary.by_category["process_error"] == 35
	assert summary.by_category["client_complaint"] == 12
	assert summary.by_origin == {"customer": 96, "branch": 0, "internal": 0}
	assert summary.by_branch["central"] == 96


def test_seed_is_idempotent(incidents_engine) -> None:
	first = seed_incidents(incidents_engine)
	second = seed_incidents(incidents_engine)

	assert first["inserted"] == 96
	assert second["inserted"] == 0
	assert second["skipped"] == 96
	assert _incident_count(incidents_engine) == 96


def test_dry_run_reports_without_a_database() -> None:
	result = seed_incidents(None, DEFAULT_CSV, dry_run=True)

	assert result["inserted"] == 96
	assert len(result["invalid"]) == 4


def test_seed_reports_invalid_rows_and_skips_them(incidents_engine) -> None:
	result = seed_incidents(incidents_engine)
	invalid_tickets = {ticket for ticket, _ in result["invalid"]}

	assert invalid_tickets == {"NXV-000017", "NXV-000043", "NXV-000086", "NXV-000090"}
	assert _incident_count(incidents_engine) == 96


def test_seed_rejects_a_missing_file(incidents_engine, tmp_path) -> None:
	with pytest.raises(FileNotFoundError):
		seed_incidents(incidents_engine, tmp_path / "nope.csv")


def test_seed_rejects_a_csv_with_missing_columns(incidents_engine, tmp_path) -> None:
	path = tmp_path / "bad.csv"
	path.write_text("ticket_id,date\nNXV-1,2024-01-01\n", encoding="utf-8")

	with pytest.raises(ValueError, match="Missing required CSV columns"):
		seed_incidents(incidents_engine, path)
