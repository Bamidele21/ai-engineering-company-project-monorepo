"""Read-only incident lookup for the support agent (Sprint 2).

This tool is the only place the agent reads live incident data. It is a
single-responsibility adapter over the *existing* incident manager, not a
parallel dataset:

* Production uses the in-process service/repository layer
  (``services.incidents.service``) with the application's SQL session. This is
  the transport ``langraph2context.md`` explicitly accepts.
* The typed ``IncidentQuery`` / ``IncidentLookupResult`` contract keeps the
  graph independent of the transport, so a future HTTP adapter can replace the
  reader without touching the nodes.

The tool is strictly read-only (list/detail only) and every call is bounded by
an explicit numeric deadline (5.0 seconds by default).
"""

from __future__ import annotations

import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable

DEFAULT_TOOL_DEADLINE = 5.0
DEADLINE_ENV = "AGENT_INCIDENT_TIMEOUT_SECONDS"

TOOL_FOUND = "found"
TOOL_EMPTY = "empty"
TOOL_NOT_FOUND = "not_found"
TOOL_TIMEOUT = "timeout"
TOOL_UNAUTHORIZED = "unauthorized"
TOOL_UNAVAILABLE = "unavailable"
TOOL_INVALID_RESPONSE = "invalid_response"

TOOL_OUTCOMES = frozenset(
    {
        TOOL_FOUND,
        TOOL_EMPTY,
        TOOL_NOT_FOUND,
        TOOL_TIMEOUT,
        TOOL_UNAUTHORIZED,
        TOOL_UNAVAILABLE,
        TOOL_INVALID_RESPONSE,
    }
)

# Only these fields ever leave the tool; ``title``/``description`` are derived
# from customer text and must never be committed to trace exports.
SAFE_RECORD_FIELDS = (
    "id",
    "status",
    "category",
    "origin",
    "branch",
    "created_at",
    "updated_at",
)

FILTER_FIELDS = ("status", "origin", "branch", "category")


class IncidentToolError(Exception):
    """A transport/reader error with an explicit discriminated ``kind``."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind if kind in TOOL_OUTCOMES else TOOL_UNAVAILABLE


@dataclass(frozen=True)
class IncidentQuery:
    """Typed tool input: a UUID or supported search filters."""

    incident_id: str | None = None
    status: str | None = None
    origin: str | None = None
    branch: str | None = None
    category: str | None = None

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> "IncidentQuery":
        data = data or {}
        incident_id = data.get("incident_id")
        if incident_id is not None:
            incident_id = str(incident_id).strip() or None
        return cls(
            incident_id=incident_id,
            status=_clean(data.get("status")),
            origin=_clean(data.get("origin")),
            branch=_clean(data.get("branch")),
            category=_clean(data.get("category")),
        )

    @property
    def filters(self) -> dict[str, str]:
        return {
            name: value
            for name in FILTER_FIELDS
            if (value := getattr(self, name))
        }

    @property
    def has_lookup(self) -> bool:
        return bool(self.incident_id or self.filters)

    def to_trace(self) -> dict[str, Any]:
        """A safe, credential-free representation for trace exports."""

        return {
            "incident_id": self.incident_id,
            "filters": self.filters,
        }


@dataclass(frozen=True)
class IncidentLookupResult:
    """Discriminated tool output. Records are present only on success."""

    outcome: str
    records: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome in (TOOL_FOUND, TOOL_EMPTY, TOOL_NOT_FOUND)

    def to_trace(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "count": len(self.records),
            "records": [dict(record) for record in self.records],
            "error": self.error,
        }


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def tool_deadline() -> float:
    """Return the configured numeric deadline (defaults to 5.0 seconds)."""

    raw = os.getenv(DEADLINE_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_TOOL_DEADLINE
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TOOL_DEADLINE
    return value if value > 0 else DEFAULT_TOOL_DEADLINE


def _validate_query(query: IncidentQuery) -> str | None:
    """Return an error message when the query is not a valid lookup."""

    if not query.has_lookup:
        return "a ticket UUID or at least one supported filter is required"
    if query.incident_id is not None:
        try:
            uuid.UUID(query.incident_id)
        except (ValueError, AttributeError, TypeError):
            return "incident_id must be a UUID"
    return None


def _validate_filters(query: IncidentQuery) -> str | None:
    """Reject filter values outside the incident manager's supported domain."""

    from packages.shared.incidents import BRANCHES, CATEGORIES, ORIGINS, STATUSES

    allowed = {
        "status": STATUSES,
        "origin": ORIGINS,
        "branch": BRANCHES,
        "category": CATEGORIES,
    }
    for name, value in query.filters.items():
        if value not in allowed[name]:
            return f"{name} is not a supported filter value"
    return None


def _safe_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _record(incident: Any) -> dict[str, Any]:
    """Project an incident (ORM object or mapping) to safe fields only."""

    if isinstance(incident, dict):
        getter = incident.get
    else:
        getter = lambda name, default=None: getattr(incident, name, default)  # noqa: E731

    record: dict[str, Any] = {}
    for name in SAFE_RECORD_FIELDS:
        value = getter(name)
        if name == "id" and value is not None:
            value = str(value)
        record[name] = _safe_text(value)
    return record


def _default_reader(query: IncidentQuery) -> Any:
    """Read the live incident manager through its service layer (read-only)."""

    # Imported lazily so importing the agent never requires a database URL.
    from database import engine
    from sqlmodel import Session

    from services.incidents.service import get_incident, list_incidents

    with Session(engine) as session:
        if query.incident_id is not None:
            return get_incident(session, uuid.UUID(query.incident_id))
        return list_incidents(
            session,
            status=query.status,
            origin=query.origin,
            branch=query.branch,
            category=query.category,
        )


def _interpret(query: IncidentQuery, raw: Any) -> IncidentLookupResult:
    if query.incident_id is not None:
        if raw is None:
            return IncidentLookupResult(TOOL_NOT_FOUND)
        return IncidentLookupResult(TOOL_FOUND, [_record(raw)])

    records = [_record(item) for item in (raw or [])]
    if not records:
        return IncidentLookupResult(TOOL_EMPTY)
    return IncidentLookupResult(TOOL_FOUND, records)


def _run_with_deadline(
    reader: Callable[[IncidentQuery], Any],
    query: IncidentQuery,
    deadline: float,
) -> tuple[str, Any]:
    """Run ``reader`` in a daemon thread and stop waiting at ``deadline``."""

    box: dict[str, Any] = {}
    finished = threading.Event()

    def _target() -> None:
        try:
            box["value"] = reader(query)
        except BaseException as error:  # noqa: BLE001 - classified below
            box["error"] = error
        finally:
            finished.set()

    thread = threading.Thread(
        target=_target, name="incident-lookup", daemon=True
    )
    thread.start()
    thread.join(deadline)

    if not finished.is_set():
        return TOOL_TIMEOUT, None
    if "error" in box:
        raise box["error"]
    return "ok", box.get("value")


def lookup_incident(
    query: IncidentQuery | dict[str, Any] | None,
    *,
    reader: Callable[[IncidentQuery], Any] | None = None,
    deadline: float | None = None,
) -> IncidentLookupResult:
    """Look up a ticket by UUID or filters within an explicit deadline.

    Never raises: every failure is mapped to a discriminated outcome so the
    graph can take an honest fallback path instead of fabricating a status.
    """

    if not isinstance(query, IncidentQuery):
        query = IncidentQuery.from_mapping(query)

    problem = _validate_query(query)
    if problem is not None:
        return IncidentLookupResult(TOOL_INVALID_RESPONSE, error=problem)

    filter_problem = _validate_filters(query)
    if filter_problem is not None:
        return IncidentLookupResult(TOOL_INVALID_RESPONSE, error=filter_problem)

    reader = reader or _default_reader
    limit = deadline if deadline is not None else tool_deadline()

    try:
        status, raw = _run_with_deadline(reader, query, limit)
    except IncidentToolError as error:
        return IncidentLookupResult(error.kind, error=_safe_error(error))
    except (ValueError, TypeError) as error:
        return IncidentLookupResult(TOOL_INVALID_RESPONSE, error=_safe_error(error))
    except Exception as error:  # noqa: BLE001 - mapped to honest fallback
        return IncidentLookupResult(TOOL_UNAVAILABLE, error=_safe_error(error))

    if status == TOOL_TIMEOUT:
        return IncidentLookupResult(
            TOOL_TIMEOUT, error=f"deadline exceeded after {limit:.1f}s"
        )
    return _interpret(query, raw)


def _safe_error(error: BaseException) -> str:
    message = str(error).strip().replace("\n", " ")
    return f"{type(error).__name__}: {message[:200]}"


__all__ = [
    "DEFAULT_TOOL_DEADLINE",
    "DEADLINE_ENV",
    "IncidentLookupResult",
    "IncidentQuery",
    "IncidentToolError",
    "SAFE_RECORD_FIELDS",
    "TOOL_EMPTY",
    "TOOL_FOUND",
    "TOOL_INVALID_RESPONSE",
    "TOOL_NOT_FOUND",
    "TOOL_OUTCOMES",
    "TOOL_TIMEOUT",
    "TOOL_UNAUTHORIZED",
    "TOOL_UNAVAILABLE",
    "lookup_incident",
    "tool_deadline",
]
