"""Request/response models for the centralized incident manager."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class IncidentRead(BaseModel):
	model_config = ConfigDict(from_attributes=True)

	id: UUID
	title: str
	description: str
	category: str
	status: str
	origin: str
	branch: str
	created_at: datetime
	updated_at: datetime


class IncidentCreate(BaseModel):
	"""Loose on purpose: the service validates fields so the API can return a
	400 that names the problematic field instead of FastAPI's default 422."""

	title: str | None = None
	description: str | None = None
	category: str | None = None
	origin: str | None = None
	branch: str | None = None
	status: str | None = None


class IncidentStatusUpdate(BaseModel):
	status: str | None = None


class IncidentSummary(BaseModel):
	total: int
	by_status: dict[str, int]
	by_category: dict[str, int]
	by_origin: dict[str, int]
	by_branch: dict[str, int]
