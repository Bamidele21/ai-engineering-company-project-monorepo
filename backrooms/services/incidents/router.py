"""HTTP endpoints for the Nexova centralized incident manager."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from database import get_sql_session
from services.Supply_directory_API.auth.dependencies import get_current_user

from .schemas import (
	IncidentCreate,
	IncidentRead,
	IncidentStatusUpdate,
	IncidentSummary,
)
from .service import (
	IncidentValidationError,
	create_incident,
	get_incident,
	get_summary,
	list_incidents,
	update_status,
)

logger = logging.getLogger("nexova.incidents")

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


def _raise_validation(error: IncidentValidationError) -> None:
	raise HTTPException(status_code=400, detail={"errors": error.errors})


@router.post("", response_model=IncidentRead, status_code=201)
def create_incident_endpoint(
	payload: IncidentCreate,
	session: Session = Depends(get_sql_session),
	_user=Depends(get_current_user),
) -> IncidentRead:
	"""Log a new incident. Validation errors name the problematic field."""
	try:
		return create_incident(session, payload)
	except IncidentValidationError as error:
		_raise_validation(error)
	except Exception as error:  # noqa: BLE001 - never leak internals
		logger.exception("Could not create incident")
		raise HTTPException(
			status_code=500, detail="The incident could not be created."
		) from error


@router.get("", response_model=list[IncidentRead])
def list_incidents_endpoint(
	status: str | None = None,
	origin: str | None = None,
	branch: str | None = None,
	category: str | None = None,
	session: Session = Depends(get_sql_session),
	_user=Depends(get_current_user),
) -> list[IncidentRead]:
	"""Return incidents, optionally filtered by status/origin/branch/category."""
	try:
		return list_incidents(
			session,
			status=status,
			origin=origin,
			branch=branch,
			category=category,
		)
	except IncidentValidationError as error:
		_raise_validation(error)
	except Exception as error:  # noqa: BLE001
		logger.exception("Could not list incidents")
		raise HTTPException(
			status_code=500, detail="The incidents could not be loaded."
		) from error


@router.get("/summary", response_model=IncidentSummary)
def summary_endpoint(
	session: Session = Depends(get_sql_session),
	_user=Depends(get_current_user),
) -> IncidentSummary:
	"""Aggregated totals by status, category, origin, and branch."""
	try:
		return get_summary(session)
	except Exception as error:  # noqa: BLE001
		logger.exception("Could not summarize incidents")
		raise HTTPException(
			status_code=500, detail="The incident summary could not be loaded."
		) from error


@router.get("/{incident_id}", response_model=IncidentRead)
def get_incident_endpoint(
	incident_id: UUID,
	session: Session = Depends(get_sql_session),
	_user=Depends(get_current_user),
) -> IncidentRead:
	try:
		incident = get_incident(session, incident_id)
	except Exception as error:  # noqa: BLE001
		logger.exception("Could not read incident %s", incident_id)
		raise HTTPException(
			status_code=500, detail="The incident could not be loaded."
		) from error
	if incident is None:
		raise HTTPException(status_code=404, detail="Incident not found")
	return incident


@router.patch("/{incident_id}/status", response_model=IncidentRead)
def update_incident_status_endpoint(
	incident_id: UUID,
	payload: IncidentStatusUpdate,
	session: Session = Depends(get_sql_session),
	_user=Depends(get_current_user),
) -> IncidentRead:
	"""Update only the lifecycle status, enforcing the allowed transitions."""
	try:
		incident = get_incident(session, incident_id)
	except Exception as error:  # noqa: BLE001
		logger.exception("Could not read incident %s", incident_id)
		raise HTTPException(
			status_code=500, detail="The incident could not be loaded."
		) from error
	if incident is None:
		raise HTTPException(status_code=404, detail="Incident not found")

	try:
		return update_status(session, incident, payload.status)
	except IncidentValidationError as error:
		_raise_validation(error)
	except Exception as error:  # noqa: BLE001
		logger.exception("Could not update incident %s", incident_id)
		raise HTTPException(
			status_code=500, detail="The incident status could not be updated."
		) from error


__all__ = ["router"]
