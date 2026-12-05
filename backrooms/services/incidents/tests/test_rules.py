"""Happy/edge/failure coverage for the shared incident rules."""

from __future__ import annotations

from datetime import timezone

import pytest

from packages.shared.incidents import (
	can_transition,
	load_records,
	title_from_description,
	transform_csv_record,
	validate_manager_fields,
	validate_record,
)


def _csv_record(**overrides) -> dict[str, str]:
	record = {
		"ticket_id": "NXV-000001",
		"date": "2024-01-18",
		"client_company": "FinServ Group",
		"category": "ACCESS",
		"description": "Role permissions not updated after department change",
		"agent_id": "AGT-08",
		"status": "CLOSED",
		"customer_email": "elena.smith13@icloud.com",
		"satisfaction_score": "5",
	}
	record.update(overrides)
	return record


def test_transform_maps_csv_row_to_manager_model() -> None:
	mapped = transform_csv_record(_csv_record())

	assert mapped["category"] == "technical_failure"
	assert mapped["status"] == "resolved"
	assert mapped["origin"] == "customer"
	assert mapped["branch"] == "central"
	assert mapped["title"] == "Role permissions not updated after department change"
	assert mapped["description"] == (
		"Role permissions not updated after department change"
	)
	assert mapped["created_at"].tzinfo == timezone.utc
	assert mapped["created_at"].hour == 0
	assert mapped["updated_at"] == mapped["created_at"]


def test_title_is_truncated_to_120_characters() -> None:
	long_description = "x" * 200
	title = title_from_description(long_description)

	assert len(title) == 120
	assert title == "x" * 120


def test_whitespace_only_description_is_invalid() -> None:
	record = _csv_record(description="   ")

	assert "invalid_description" in validate_record(record)
	with pytest.raises(ValueError, match="empty after building the title"):
		transform_csv_record(record)


def test_unmapped_status_and_category_are_rejected() -> None:
	with pytest.raises(ValueError, match="Unmapped status"):
		transform_csv_record(_csv_record(status="PENDING"))

	with pytest.raises(ValueError, match="Unmapped category"):
		transform_csv_record(_csv_record(category="UNKNOWN"))


def test_invalid_date_is_rejected() -> None:
	with pytest.raises(ValueError, match="Invalid date"):
		transform_csv_record(_csv_record(date="18/01/2024"))


@pytest.mark.parametrize(
	("current", "target"),
	[
		("open", "in_progress"),
		("open", "discarded"),
		("in_progress", "resolved"),
		("in_progress", "discarded"),
	],
)
def test_valid_transitions(current: str, target: str) -> None:
	assert can_transition(current, target) is True


@pytest.mark.parametrize(
	("current", "target"),
	[
		("open", "resolved"),
		("open", "open"),
		("resolved", "in_progress"),
		("discarded", "open"),
		("resolved", "discarded"),
	],
)
def test_invalid_transitions(current: str, target: str) -> None:
	assert can_transition(current, target) is False


def test_validate_manager_fields_flags_each_missing_field() -> None:
	errors = validate_manager_fields(
		title=" ",
		description="",
		category="nope",
		origin="nope",
		branch="nope",
	)

	assert {error["field"] for error in errors} == {
		"title",
		"description",
		"category",
		"origin",
		"branch",
	}


def test_validate_manager_fields_accepts_valid_input() -> None:
	assert (
		validate_manager_fields(
			title="Server down",
			description="The ATS is unreachable",
			category="technical_failure",
			origin="branch",
			branch="miami_office",
			status="open",
		)
		== []
	)


def test_load_records_rejects_missing_columns(tmp_path) -> None:
	path = tmp_path / "bad.csv"
	path.write_text("ticket_id,date\nNXV-1,2024-01-01\n", encoding="utf-8")

	with pytest.raises(ValueError, match="Missing required CSV columns"):
		load_records(path)


def test_load_records_rejects_empty_file(tmp_path) -> None:
	path = tmp_path / "empty.csv"
	path.write_text("", encoding="utf-8")

	with pytest.raises(ValueError, match="header row"):
		load_records(path)
