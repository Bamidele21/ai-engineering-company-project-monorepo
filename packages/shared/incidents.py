"""Shared Nexova incident rules.

This module is the single source of truth for:

1. The CSV analyzer validation rules (``TECHNICAL`` / ``OPEN`` ... codes).
2. The centralized incident manager domain values (``technical_failure`` /
   ``open`` ... codes) defined in the CIM company briefing.
3. The CSV -> manager transformations used by the seed script.

Both ``scripts/CSV_analyzer/analyze.py`` and the incident API import from here
so the validation logic is never duplicated.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List

# --- CSV analyzer schema ---------------------------------------------------

VALID_CATEGORIES = ("TECHNICAL", "BILLING", "ACCESS", "HR_QUERY", "COMPLAINT")
VALID_STATUSES = ("OPEN", "CLOSED", "DISCARDED")
AGENT_ID_PATTERN = re.compile(r"^AGT-\d{2}$")

INVALID_LABELS = {
	"missing_client_company": "Missing client_company",
	"invalid_category": "Invalid or missing category",
	"invalid_email": "Invalid or missing email",
	"closed_without_score": "Closed ticket, no score",
	"invalid_description": "Invalid or missing description",
	"invalid_agent_id": "Invalid or missing agent_id",
	"invalid_satisfaction_score": "Satisfaction score out of range",
	"invalid_date": "Invalid or missing date",
	"unmapped_status": "Status cannot be mapped to the manager lifecycle",
	"unmapped_category": "Category cannot be mapped to a manager category",
	"empty_title": "Description is empty after building the title",
}

CSV_REQUIRED_FIELDS = {
	"ticket_id",
	"date",
	"client_company",
	"category",
	"description",
	"agent_id",
	"status",
	"customer_email",
	"satisfaction_score",
}

# --- Incident manager schema ----------------------------------------------

BRANCHES = ("central", "valencia_operations", "miami_office", "remote")

BRANCH_LABELS = {
	"central": "Central — Valencia HQ",
	"valencia_operations": "Valencia — Operations",
	"miami_office": "Miami Office",
	"remote": "Remote (no fixed office)",
}

CATEGORIES = (
	"technical_failure",
	"process_error",
	"client_complaint",
	"candidate_issue",
	"staff_issue",
	"sla_breach",
	"data_quality",
	"other",
)

STATUSES = ("open", "in_progress", "resolved", "discarded")

ORIGINS = ("customer", "branch", "internal")

STATUS_MAP = {
	"OPEN": "open",
	"CLOSED": "resolved",
	"DISCARDED": "discarded",
}

CATEGORY_MAP = {
	"TECHNICAL": "technical_failure",
	"BILLING": "process_error",
	"ACCESS": "technical_failure",
	"HR_QUERY": "process_error",
	"COMPLAINT": "client_complaint",
}

# Business lifecycle: resolved and discarded are final.
ALLOWED_TRANSITIONS = {
	"open": frozenset({"in_progress", "discarded"}),
	"in_progress": frozenset({"resolved", "discarded"}),
	"resolved": frozenset(),
	"discarded": frozenset(),
}

TITLE_MAX_LENGTH = 120


# --- CSV loading and validation -------------------------------------------


def clean(value: object) -> str:
	"""Return a trimmed string while tolerating missing CSV values."""
	return str(value or "").strip()


def validate_record(record: Dict[str, str]) -> List[str]:
	"""Return rule keys for a record that is invalid or incomplete."""
	errors: List[str] = []
	if not clean(record.get("client_company")):
		errors.append("missing_client_company")

	if clean(record.get("category")) not in VALID_CATEGORIES:
		errors.append("invalid_category")

	if len(clean(record.get("description"))) < 5:
		errors.append("invalid_description")

	if not AGENT_ID_PATTERN.fullmatch(clean(record.get("agent_id"))):
		errors.append("invalid_agent_id")

	if "@" not in clean(record.get("customer_email")):
		errors.append("invalid_email")

	status = clean(record.get("status"))
	score_text = clean(record.get("satisfaction_score"))
	if status == "CLOSED" and not score_text:
		errors.append("closed_without_score")
	elif score_text:
		try:
			score = int(score_text)
		except ValueError:
			errors.append("invalid_satisfaction_score")
		else:
			if not 1 <= score <= 5:
				errors.append("invalid_satisfaction_score")

	return errors


def load_records(path: Path) -> List[Dict[str, str]]:
	"""Load incident records from a UTF-8, comma-separated CSV file."""
	with path.open("r", encoding="utf-8-sig", newline="") as source:
		reader = csv.DictReader(source)
		if reader.fieldnames is None:
			raise ValueError("The CSV file does not contain a header row.")

		missing_fields = sorted(CSV_REQUIRED_FIELDS - set(reader.fieldnames))
		if missing_fields:
			raise ValueError("Missing required CSV columns: " + ", ".join(missing_fields))

		return [dict(record) for record in reader]


# --- CSV -> manager transformations ---------------------------------------


def title_from_description(description: object) -> str:
	"""Build the manager title from the first 120 trimmed description chars."""
	return clean(description)[:TITLE_MAX_LENGTH]


def parse_created_at(value: object) -> datetime:
	"""Parse ``YYYY-MM-DD`` as midnight UTC (the CSV has no time component)."""
	text = clean(value)
	try:
		parsed = datetime.strptime(text, "%Y-%m-%d")
	except ValueError as error:
		raise ValueError(f"Invalid date: {text or '<empty>'}") from error
	return parsed.replace(tzinfo=timezone.utc)


def transform_csv_record(record: Dict[str, str]) -> Dict[str, object]:
	"""Map one validated CSV row to the centralized incident manager model.

	Raises ``ValueError`` with a human-readable reason when the row cannot be
	mapped (unknown status/category or an empty title).
	"""
	description = str(record.get("description") or "")
	title = title_from_description(description)
	if not title:
		raise ValueError("Description is empty after building the title")

	raw_status = clean(record.get("status"))
	if raw_status not in STATUS_MAP:
		raise ValueError(f"Unmapped status: {raw_status or '<empty>'}")
	status = STATUS_MAP[raw_status]

	raw_category = clean(record.get("category"))
	if raw_category not in CATEGORY_MAP:
		raise ValueError(f"Unmapped category: {raw_category or '<empty>'}")
	category = CATEGORY_MAP[raw_category]

	created_at = parse_created_at(record.get("date"))

	return {
		"title": title,
		"description": description,
		"category": category,
		"status": status,
		"origin": "customer",
		"branch": "central",
		"created_at": created_at,
		"updated_at": created_at,
	}


# --- Manager validation ----------------------------------------------------


def _field_error(field: str, message: str) -> Dict[str, str]:
	return {"field": field, "message": message}


def validate_manager_fields(
	*,
	title: object,
	description: object,
	category: object,
	origin: object,
	branch: object,
	status: object | None = None,
) -> List[Dict[str, str]]:
	"""Validate a create payload, returning ``[{field, message}]`` errors."""
	errors: List[Dict[str, str]] = []
	if not clean(title):
		errors.append(_field_error("title", "Title is required."))
	if not clean(description):
		errors.append(_field_error("description", "Description is required."))
	if clean(category) not in CATEGORIES:
		errors.append(_field_error("category", "Choose a valid category."))
	if clean(origin) not in ORIGINS:
		errors.append(_field_error("origin", "Choose a valid origin."))
	if clean(branch) not in BRANCHES:
		errors.append(_field_error("branch", "Choose a valid branch."))
	if status is not None and clean(status) not in STATUSES:
		errors.append(_field_error("status", "Choose a valid status."))
	return errors


def can_transition(current: object, target: object) -> bool:
	"""Return True when ``current -> target`` is a valid lifecycle step."""
	return clean(target) in ALLOWED_TRANSITIONS.get(clean(current), frozenset())


def summarize_counts(rows: Iterable[str], allowed: Iterable[str]) -> Dict[str, int]:
	"""Count values, always returning every allowed key (zero-filled)."""
	counts = Counter(clean(row) for row in rows)
	return {value: counts.get(value, 0) for value in allowed}


__all__ = [
	"AGENT_ID_PATTERN",
	"ALLOWED_TRANSITIONS",
	"BRANCHES",
	"BRANCH_LABELS",
	"CATEGORIES",
	"CATEGORY_MAP",
	"CSV_REQUIRED_FIELDS",
	"INVALID_LABELS",
	"ORIGINS",
	"STATUSES",
	"STATUS_MAP",
	"TITLE_MAX_LENGTH",
	"VALID_CATEGORIES",
	"VALID_STATUSES",
	"can_transition",
	"clean",
	"load_records",
	"parse_created_at",
	"summarize_counts",
	"title_from_description",
	"transform_csv_record",
	"validate_manager_fields",
	"validate_record",
]
