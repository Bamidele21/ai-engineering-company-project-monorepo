"""Business rules for the centralized incident manager."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlmodel import Session, select

from packages.shared.incidents import (
	BRANCHES,
	CATEGORIES,
	ORIGINS,
	STATUSES,
	can_transition,
	clean,
	summarize_counts,
	validate_manager_fields,
)

from .models import Incident
from .schemas import IncidentCreate, IncidentSummary


class IncidentValidationError(Exception):
	"""Raised for one or more field errors; the router maps it to HTTP 400."""

	def __init__(self, errors: list[dict[str, str]]):
		super().__init__("Invalid incident payload")
		self.errors = errors


def _utcnow() -> datetime:
	return datetime.now(timezone.utc)


def _validate_filter(
	field: str, value: str | None, allowed: tuple[str, ...]
) -> str | None:
	if value is None or value == "":
		return None
	if value not in allowed:
		raise IncidentValidationError(
			[{"field": field, "message": f"Choose a valid {field}."}]
		)
	return value


def create_incident(session: Session, payload: IncidentCreate) -> Incident:
	"""Validate and persist a new incident, defaulting its status to ``open``."""
	status_value = clean(payload.status) or "open"
	errors = validate_manager_fields(
		title=payload.title,
		description=payload.description,
		category=payload.category,
		origin=payload.origin,
		branch=payload.branch,
		status=status_value,
	)
	if errors:
		raise IncidentValidationError(errors)

	now = _utcnow()
	incident = Incident(
		title=clean(payload.title),
		description=clean(payload.description),
		category=clean(payload.category),
		status=status_value,
		origin=clean(payload.origin),
		branch=clean(payload.branch),
		created_at=now,
		updated_at=now,
	)
	session.add(incident)
	session.commit()
	session.refresh(incident)
	return incident


def list_incidents(
	session: Session,
	*,
	status: str | None = None,
	origin: str | None = None,
	branch: str | None = None,
	category: str | None = None,
) -> list[Incident]:
	"""Return incidents newest-first, applying optional exact-match filters."""
	status = _validate_filter("status", status, STATUSES)
	origin = _validate_filter("origin", origin, ORIGINS)
	branch = _validate_filter("branch", branch, BRANCHES)
	category = _validate_filter("category", category, CATEGORIES)

	statement = select(Incident)
	if status:
		statement = statement.where(Incident.status == status)
	if origin:
		statement = statement.where(Incident.origin == origin)
	if branch:
		statement = statement.where(Incident.branch == branch)
	if category:
		statement = statement.where(Incident.category == category)
	statement = statement.order_by(Incident.created_at.desc(), Incident.id.desc())
	return list(session.exec(statement).all())


def get_incident(session: Session, incident_id: UUID) -> Incident | None:
	return session.get(Incident, incident_id)


def update_status(
	session: Session, incident: Incident, new_status: str | None
) -> Incident:
	"""Apply a lifecycle transition; reject invalid or final-state moves."""
	target = clean(new_status)
	if target not in STATUSES:
		raise IncidentValidationError(
			[{"field": "status", "message": "Choose a valid status."}]
		)
	if not can_transition(incident.status, target):
		raise IncidentValidationError(
			[
				{
					"field": "status",
					"message": (
						f"An incident cannot move from '{incident.status}' "
						f"to '{target}'."
					),
				}
			]
		)

	incident.status = target
	incident.updated_at = _utcnow()
	session.add(incident)
	session.commit()
	session.refresh(incident)
	return incident


def get_summary(session: Session) -> IncidentSummary:
	"""Aggregate totals by status, category, origin, and branch.

	Every allowed value is always present (zero-filled) so the API is stable on
	an empty database.
	"""
	rows = session.exec(
		select(
			Incident.status,
			Incident.category,
			Incident.origin,
			Incident.branch,
		)
	).all()
	statuses = [row[0] for row in rows]
	categories = [row[1] for row in rows]
	origins = [row[2] for row in rows]
	branches = [row[3] for row in rows]

	return IncidentSummary(
		total=len(rows),
		by_status=summarize_counts(statuses, STATUSES),
		by_category=summarize_counts(categories, CATEGORIES),
		by_origin=summarize_counts(origins, ORIGINS),
		by_branch=summarize_counts(branches, BRANCHES),
	)


__all__ = [
	"IncidentValidationError",
	"create_incident",
	"get_incident",
	"get_summary",
	"list_incidents",
	"update_status",
]
