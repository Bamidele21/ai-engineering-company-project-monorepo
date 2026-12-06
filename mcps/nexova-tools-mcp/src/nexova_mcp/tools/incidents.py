"""Incidents Manager tools exposed over MCP.

These tools are thin, typed wrappers over :class:`IncidentsClient`. They reuse
the real Nexova incident taxonomy from ``packages.shared.incidents`` so a
generic "update anything" endpoint can never drift from the manager's rules.
Status changes always go through the lifecycle endpoint.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any
from uuid import UUID

from pydantic import BeforeValidator, Field

# Importing the relative client first loads ``config`` (which puts the repo root
# on sys.path), so ``packages.shared.incidents`` is importable even when this
# module is imported directly (e.g. by tests).
from ..clients.incidents import IncidentsClient
from ..errors import ErrorCode, ToolError, ok_payload
from ._common import blank_to_none
from packages.shared.incidents import (
    BRANCHES,
    CATEGORIES,
    ORIGINS,
    STATUSES,
    validate_manager_fields,
)


def _incident_uuid(value: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError) as error:
        raise ToolError(
            ErrorCode.VALIDATION_ERROR,
            "incident_id must be a valid UUID.",
            {"incident_id": str(value)},
        ) from error


def _choice(name: str, value: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ToolError(
            ErrorCode.VALIDATION_ERROR,
            f"{name} must be one of: {', '.join(allowed)}.",
            {"field": name, "allowed": list(allowed), "received": value},
        )
    return value


def make_create_incident(client: IncidentsClient):
    """Build the ``create_incident`` tool bound to an Incidents client."""

    def create_incident(
        title: Annotated[
            str, Field(description="Short, human-readable incident title.")
        ],
        description: Annotated[
            str,
            Field(
                description="What happened, in enough detail for the support team to act."
            ),
        ],
        category: Annotated[
            str,
            Field(
                description=(
                    "Incident category. One of: " + ", ".join(CATEGORIES) + "."
                )
            ),
        ],
        origin: Annotated[
            str,
            Field(
                description="Who raised it. One of: " + ", ".join(ORIGINS) + "."
            ),
        ],
        branch: Annotated[
            str,
            Field(
                description=(
                    "Owning branch. One of: " + ", ".join(BRANCHES) + "."
                )
            ),
        ],
        status: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(
                description=(
                    "Optional initial status (defaults to open). One of: "
                    + ", ".join(STATUSES)
                    + "."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Create a new Nexova Incidents Manager ticket.

        Requires scope ``incidents:write``. The manager validates the field
        values and returns the created incident (id, status, category, origin,
        branch, timestamps). Status changes after creation must use
        ``update_incident_status`` (the lifecycle endpoint).
        """

        errors = validate_manager_fields(
            title=title,
            description=description,
            category=category,
            origin=origin,
            branch=branch,
            status=status,
        )
        if errors:
            raise ToolError(
                ErrorCode.VALIDATION_ERROR,
                "Invalid incident payload.",
                {"field_errors": errors},
            )

        payload: dict[str, Any] = {
            "title": title,
            "description": description,
            "category": category,
            "origin": origin,
            "branch": branch,
        }
        if status is not None:
            payload["status"] = status

        return ok_payload(client.create(payload))

    return create_incident


def make_get_incident_status(client: IncidentsClient):
    """Build the read-only ``get_incident_status`` tool."""

    def get_incident_status(
        incident_id: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(
                description=(
                    "Exact incident UUID to read. Provide this or at least one "
                    "supported filter."
                )
            ),
        ] = None,
        status: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(description="Filter by status. One of: " + ", ".join(STATUSES)),
        ] = None,
        origin: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(description="Filter by origin. One of: " + ", ".join(ORIGINS)),
        ] = None,
        branch: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(description="Filter by branch. One of: " + ", ".join(BRANCHES)),
        ] = None,
        category: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(
                description="Filter by category. One of: " + ", ".join(CATEGORIES)
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Read incident status without modifying anything.

        Requires scope ``incidents:read``. Pass ``incident_id`` for one ticket,
        or one or more filters (status/origin/branch/category) to list matching
        tickets. Returns ``{count, incidents}``; an empty result is honest, not
        an inferred status. This tool never creates or edits incidents.
        """

        if incident_id is not None:
            identifier = _incident_uuid(incident_id)
            incident = client.get(identifier)
            return ok_payload({"count": 1, "incidents": [incident]})

        filters: dict[str, str | None] = {
            "status": status,
            "origin": origin,
            "branch": branch,
            "category": category,
        }
        allowed = {
            "status": STATUSES,
            "origin": ORIGINS,
            "branch": BRANCHES,
            "category": CATEGORIES,
        }
        for name, value in filters.items():
            if value is not None:
                _choice(name, value, allowed[name])

        if not any(value is not None for value in filters.values()):
            raise ToolError(
                ErrorCode.VALIDATION_ERROR,
                "Provide incident_id or at least one supported filter "
                "(status, origin, branch, category).",
            )

        incidents = client.list(**filters)
        return ok_payload({"count": len(incidents), "incidents": incidents})

    return get_incident_status


def make_update_incident_status(client: IncidentsClient):
    """Build the lifecycle ``update_incident_status`` tool."""

    def update_incident_status(
        incident_id: Annotated[str, Field(description="Exact incident UUID.")],
        status: Annotated[
            str,
            Field(
                description=(
                    "Target lifecycle status. One of: "
                    + ", ".join(STATUSES)
                    + ". Allowed transitions: open -> in_progress|discarded, "
                    "in_progress -> resolved|discarded; resolved/discarded are final."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Update ONLY an incident's lifecycle status.

        Requires scope ``incidents:write``. This calls the manager's dedicated
        ``PATCH /api/incidents/{id}/status`` endpoint (never a generic PATCH on
        the resource). Invalid lifecycle moves are rejected with
        ``invalid_transition``. Returns the updated incident.
        """

        identifier = _incident_uuid(incident_id)
        target = _choice("status", status, STATUSES)
        return ok_payload(client.update_status(identifier, target))

    return update_incident_status


__all__ = [
    "make_create_incident",
    "make_get_incident_status",
    "make_update_incident_status",
]
