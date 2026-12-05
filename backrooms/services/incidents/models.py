"""SQLModel tables for the centralized incident manager."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
	return datetime.now(timezone.utc)


class Incident(SQLModel, table=True):
	"""A Nexova incident: technical failure, complaint, process error, etc."""

	__tablename__ = "incidents"

	id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
	title: str
	description: str
	category: str = Field(index=True)
	status: str = Field(default="open", index=True)
	origin: str = Field(index=True)
	branch: str = Field(index=True)
	created_at: datetime = Field(default_factory=_utcnow)
	updated_at: datetime = Field(default_factory=_utcnow)


class IncidentSeedRef(SQLModel, table=True):
	"""Idempotency map for CSV seeding: ticket_id -> incident id.

	The briefing says the CSV ``ticket_id`` is a duplicate-control value that is
	not stored on the incident itself. Keeping it in this internal table keeps
	the ``Incident`` model exactly as specified while making reruns safe.
	"""

	__tablename__ = "incident_seed_refs"

	ticket_id: str = Field(primary_key=True)
	incident_id: uuid.UUID = Field(foreign_key="incidents.id", index=True)
	created_at: datetime = Field(default_factory=_utcnow)
