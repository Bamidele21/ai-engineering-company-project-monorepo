"""Business rules for RFP ticket persistence and status transitions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlmodel import Session

from services.rfp import storage
from services.rfp.models import RfpDepartmentSection, RfpMetadata, RfpTicket
from services.rfp.status import (
    ANALYZING,
    DISCARDED,
    FAILED,
    INTAKE_COMPLETE,
    InvalidStatusTransition,
    can_transition,
)

HANDOFF_SCHEMA = "rfp_intake.handoff.v1"
MAX_ERROR_CHARS = 2_000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sanitize_error(error: BaseException) -> str:
    message = f"{type(error).__name__}: {error}".strip()
    return message[:MAX_ERROR_CHARS] or "RFP intake failed"


def transition_ticket(
    session: Session,
    ticket: RfpTicket,
    target: str,
    *,
    error_message: str | None = None,
) -> RfpTicket:
    """Apply a lifecycle transition, rejecting anything Part 1 forbids."""

    if not can_transition(ticket.status, target):
        raise InvalidStatusTransition(
            f"Cannot move RFP ticket {ticket.id} from {ticket.status} to {target}"
        )
    ticket.status = target
    ticket.updated_at = _utcnow()
    if target == FAILED:
        ticket.error_message = (error_message or "RFP intake failed")[:MAX_ERROR_CHARS]
    elif target == ANALYZING:
        ticket.error_message = None
    session.add(ticket)
    session.commit()
    session.refresh(ticket)
    return ticket


def mark_discarded(
    session: Session, ticket: RfpTicket, classification: dict[str, Any]
) -> RfpTicket:
    ticket.classification = dict(classification)
    ticket.updated_at = _utcnow()
    session.add(ticket)
    session.commit()
    session.refresh(ticket)
    return transition_ticket(session, ticket, DISCARDED)


def mark_failed(
    session: Session, ticket_id: uuid.UUID, error: BaseException | str
) -> RfpTicket | None:
    """Mark an analyzing ticket failed without downgrading a terminal result."""

    ticket = storage.get_ticket(session, ticket_id)
    if ticket is None:
        return None
    message = (
        sanitize_error(error) if isinstance(error, BaseException) else str(error)[:MAX_ERROR_CHARS]
    )
    if ticket.status == FAILED:
        ticket.error_message = message
        ticket.updated_at = _utcnow()
        session.add(ticket)
        session.commit()
        session.refresh(ticket)
        return ticket
    if ticket.status != ANALYZING:
        return ticket
    return transition_ticket(session, ticket, FAILED, error_message=message)


def _metadata_payload(metadata: RfpMetadata) -> dict[str, Any]:
    return {
        "client_name": metadata.client_name,
        "client_hq": metadata.client_hq,
        "client_hq_raw": metadata.client_hq_raw,
        "currency": metadata.currency,
        "services_requested": list(metadata.services_requested),
        "departments_needed": list(metadata.departments_needed),
        "language": metadata.language,
        "scope": metadata.scope,
        "deadline": metadata.deadline,
        "budget_range": metadata.budget_range,
        "volume": dict(metadata.volume),
        "missing_fields": list(metadata.missing_fields),
        "readability": dict(metadata.readability),
        "word_count": metadata.word_count,
        "estimated_tokens": metadata.estimated_tokens,
    }


def _section_payload(section: RfpDepartmentSection) -> dict[str, Any]:
    return {
        "department_id": section.department_id,
        "owner": section.owner_name,
        "key_aspects": dict(section.key_aspects),
        "open_questions": list(section.open_questions),
    }


def build_handoff(
    ticket: RfpTicket,
    metadata: RfpMetadata,
    sections: Iterable[RfpDepartmentSection],
    synthesis: dict[str, Any],
) -> dict[str, Any]:
    """Part 2 starts from this payload — no PDF re-parsing required."""

    return {
        "schema": HANDOFF_SCHEMA,
        "ticket_id": str(ticket.id),
        "rfp_id": ticket.rfp_id,
        "status": INTAKE_COMPLETE,
        "metadata": _metadata_payload(metadata),
        "departments": [_section_payload(section) for section in sections],
        "synthesis": dict(synthesis),
        "markdown_path": ticket.markdown_path,
        "completed_at": _utcnow().isoformat(),
    }


def mark_intake_complete(
    session: Session,
    ticket: RfpTicket,
    *,
    metadata_values: dict[str, Any],
    sections: list[dict[str, Any]],
    routing_plan: dict[str, Any],
    synthesis: dict[str, Any],
) -> dict[str, Any]:
    metadata = storage.upsert_metadata(session, ticket.id, metadata_values)
    stored_sections = storage.replace_sections(session, ticket.id, sections)
    storage.save_routing_plan(session, ticket, routing_plan)
    handoff = build_handoff(ticket, metadata, stored_sections, synthesis)
    storage.save_handoff(session, ticket, handoff)
    transition_ticket(session, ticket, INTAKE_COMPLETE)
    return handoff


def prepare_reprocess(session: Session, ticket: RfpTicket) -> RfpTicket:
    """Reset a failed/discarded/stale ticket so the worker can run it again."""

    if ticket.status == INTAKE_COMPLETE:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} is already complete and must not be reprocessed"
        )
    storage.reset_ticket_results(session, ticket)
    if ticket.status != ANALYZING:
        transition_ticket(session, ticket, ANALYZING)
    return ticket
