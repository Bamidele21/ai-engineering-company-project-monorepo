"""Persistence helpers for RFP tickets, metadata, and department sections."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import delete
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from services.rfp.db import get_engine
from services.rfp.models import (
    RfpDepartmentSection,
    RfpMetadata,
    RfpResponseRun,
    RfpTicket,
)

_METADATA_FIELDS = (
    "client_name",
    "client_hq",
    "client_hq_raw",
    "currency",
    "services_requested",
    "departments_needed",
    "language",
    "scope",
    "deadline",
    "budget_range",
    "volume",
    "missing_fields",
    "readability",
    "word_count",
    "estimated_tokens",
    "raw_extraction",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_rfp_schema(engine: Engine | None = None) -> None:
    """Create the RFP tables on PostgreSQL or a SQLite test engine."""

    target = engine or get_engine()
    from sqlmodel import SQLModel

    SQLModel.metadata.create_all(
        target,
        tables=[
            RfpTicket.__table__,
            RfpMetadata.__table__,
            RfpDepartmentSection.__table__,
            RfpResponseRun.__table__,
        ],
        checkfirst=True,
    )


def create_ticket(
    session: Session,
    *,
    ticket_id: uuid.UUID,
    rfp_id: str,
    source_filename: str,
    raw_pdf_path: str,
    uploader_user_id: str | None = None,
    celery_task_id: str | None = None,
) -> RfpTicket:
    ticket = RfpTicket(
        id=ticket_id,
        rfp_id=rfp_id,
        source_filename=source_filename,
        raw_pdf_path=raw_pdf_path,
        uploader_user_id=uploader_user_id,
        celery_task_id=celery_task_id,
    )
    session.add(ticket)
    session.commit()
    session.refresh(ticket)
    return ticket


def get_ticket(session: Session, ticket_id: uuid.UUID | str) -> RfpTicket | None:
    key = uuid.UUID(str(ticket_id)) if not isinstance(ticket_id, uuid.UUID) else ticket_id
    return session.get(RfpTicket, key)


def list_tickets(
    session: Session,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[RfpTicket]:
    statement = select(RfpTicket).order_by(RfpTicket.created_at.desc())
    if status:
        statement = statement.where(RfpTicket.status == status)
    statement = statement.offset(offset).limit(limit)
    return list(session.exec(statement).all())


def get_metadata(session: Session, ticket_id: uuid.UUID) -> RfpMetadata | None:
    return session.get(RfpMetadata, ticket_id)


def get_metadata_for_tickets(
    session: Session, ticket_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, RfpMetadata]:
    ids = list(ticket_ids)
    if not ids:
        return {}
    rows = session.exec(
        select(RfpMetadata).where(RfpMetadata.ticket_id.in_(ids))
    ).all()
    return {row.ticket_id: row for row in rows}


def get_sections(
    session: Session, ticket_id: uuid.UUID
) -> list[RfpDepartmentSection]:
    return list(
        session.exec(
            select(RfpDepartmentSection)
            .where(RfpDepartmentSection.ticket_id == ticket_id)
            .order_by(RfpDepartmentSection.created_at)
        ).all()
    )


def set_markdown_path(session: Session, ticket: RfpTicket, path: str) -> None:
    ticket.markdown_path = path
    ticket.updated_at = _utcnow()
    session.add(ticket)
    session.commit()
    session.refresh(ticket)


def save_classification(
    session: Session, ticket: RfpTicket, classification: dict[str, Any]
) -> None:
    ticket.classification = dict(classification)
    ticket.updated_at = _utcnow()
    session.add(ticket)
    session.commit()
    session.refresh(ticket)


def save_routing_plan(
    session: Session, ticket: RfpTicket, plan: dict[str, Any]
) -> None:
    ticket.routing_plan = dict(plan)
    ticket.updated_at = _utcnow()
    session.add(ticket)
    session.commit()
    session.refresh(ticket)


def upsert_metadata(
    session: Session, ticket_id: uuid.UUID, values: dict[str, Any]
) -> RfpMetadata:
    record = session.get(RfpMetadata, ticket_id)
    if record is None:
        record = RfpMetadata(ticket_id=ticket_id)
    for field in _METADATA_FIELDS:
        if field in values and values[field] is not None:
            setattr(record, field, values[field])
    record.updated_at = _utcnow()
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


def replace_sections(
    session: Session,
    ticket_id: uuid.UUID,
    sections: Iterable[dict[str, Any]],
) -> list[RfpDepartmentSection]:
    """Delete-then-insert keeps worker retries and reprocessing idempotent."""

    session.execute(
        delete(RfpDepartmentSection).where(
            RfpDepartmentSection.ticket_id == ticket_id
        )
    )
    created: list[RfpDepartmentSection] = []
    for section in sections:
        record = RfpDepartmentSection(
            ticket_id=ticket_id,
            department_id=str(section["department_id"]),
            owner_name=str(section.get("owner") or section.get("owner_name") or ""),
            key_aspects=dict(section.get("key_aspects") or {}),
            open_questions=list(section.get("open_questions") or []),
            relevant_extracts=list(section.get("relevant_extracts") or []),
            rationale=section.get("rationale"),
        )
        session.add(record)
        created.append(record)
    session.commit()
    for record in created:
        session.refresh(record)
    return created


def save_handoff(
    session: Session, ticket: RfpTicket, payload: dict[str, Any]
) -> None:
    ticket.handoff_payload = dict(payload)
    ticket.updated_at = _utcnow()
    session.add(ticket)
    session.commit()
    session.refresh(ticket)


def reset_ticket_results(session: Session, ticket: RfpTicket) -> None:
    """Clear previous results before a reprocess; keep the uploaded PDF."""

    session.execute(
        delete(RfpDepartmentSection).where(
            RfpDepartmentSection.ticket_id == ticket.id
        )
    )
    session.execute(
        delete(RfpResponseRun).where(RfpResponseRun.ticket_id == ticket.id)
    )
    metadata = session.get(RfpMetadata, ticket.id)
    if metadata is not None:
        session.delete(metadata)
    ticket.classification = None
    ticket.routing_plan = None
    ticket.handoff_payload = None
    ticket.error_message = None
    ticket.markdown_path = None
    ticket.updated_at = _utcnow()
    session.add(ticket)
    session.commit()
    session.refresh(ticket)


# ---------------------------------------------------------------------------
# Part 2: response runs and per-section drafts/evaluations
# ---------------------------------------------------------------------------

_UNSET = object()


def create_response_run(
    session: Session,
    *,
    ticket_id: uuid.UUID,
    state: str = "queued",
    celery_task_id: str | None = None,
    commit: bool = True,
) -> RfpResponseRun:
    run = RfpResponseRun(
        ticket_id=ticket_id, state=state, celery_task_id=celery_task_id
    )
    session.add(run)
    if commit:
        session.commit()
        session.refresh(run)
    else:
        session.flush()
    return run


def get_response_run(
    session: Session, run_id: uuid.UUID | str
) -> RfpResponseRun | None:
    key = uuid.UUID(str(run_id)) if not isinstance(run_id, uuid.UUID) else run_id
    return session.get(RfpResponseRun, key)


def get_latest_response_run(
    session: Session, ticket_id: uuid.UUID
) -> RfpResponseRun | None:
    statement = (
        select(RfpResponseRun)
        .where(RfpResponseRun.ticket_id == ticket_id)
        .order_by(RfpResponseRun.created_at.desc())
        .limit(1)
    )
    return session.exec(statement).first()


def get_latest_response_runs_for_tickets(
    session: Session, ticket_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, RfpResponseRun]:
    ids = list(ticket_ids)
    if not ids:
        return {}
    rows = session.exec(
        select(RfpResponseRun)
        .where(RfpResponseRun.ticket_id.in_(ids))
        .order_by(RfpResponseRun.created_at.desc())
    ).all()
    latest: dict[uuid.UUID, RfpResponseRun] = {}
    for row in rows:
        latest.setdefault(row.ticket_id, row)
    return latest


def update_response_run(
    session: Session,
    run: RfpResponseRun,
    *,
    state: str | None = None,
    phase: Any = _UNSET,
    handoff_payload: Any = _UNSET,
    error_message: Any = _UNSET,
    runner_attempts: int | None = None,
    started_at: Any = _UNSET,
    finished_at: Any = _UNSET,
    commit: bool = True,
) -> RfpResponseRun:
    if state is not None:
        run.state = state
    if phase is not _UNSET:
        run.phase = phase
    if handoff_payload is not _UNSET:
        run.handoff_payload = handoff_payload
    if error_message is not _UNSET:
        run.error_message = error_message
    if runner_attempts is not None:
        run.runner_attempts = runner_attempts
    if started_at is not _UNSET:
        run.started_at = started_at
    if finished_at is not _UNSET:
        run.finished_at = finished_at
    run.updated_at = _utcnow()
    session.add(run)
    if commit:
        session.commit()
        session.refresh(run)
    return run


def update_section_response(
    session: Session,
    ticket_id: uuid.UUID,
    department_id: str,
    *,
    draft_content: Any = _UNSET,
    evaluation_results: Any = _UNSET,
    commit: bool = True,
) -> RfpDepartmentSection | None:
    section = session.exec(
        select(RfpDepartmentSection).where(
            RfpDepartmentSection.ticket_id == ticket_id,
            RfpDepartmentSection.department_id == department_id,
        )
    ).first()
    if section is None:
        return None
    if draft_content is not _UNSET:
        section.draft_content = draft_content
    if evaluation_results is not _UNSET:
        section.evaluation_results = evaluation_results
    section.updated_at = _utcnow()
    session.add(section)
    if commit:
        session.commit()
        session.refresh(section)
    return section


def reset_response_results(session: Session, ticket_id: uuid.UUID) -> None:
    """Clear drafts/evaluations for a re-run; keep key aspects and run history."""

    sections = session.exec(
        select(RfpDepartmentSection).where(
            RfpDepartmentSection.ticket_id == ticket_id
        )
    ).all()
    for section in sections:
        section.draft_content = None
        section.evaluation_results = None
        section.updated_at = _utcnow()
        session.add(section)
    session.commit()


def save_response_result(
    session: Session,
    ticket: RfpTicket,
    run: RfpResponseRun,
    *,
    sections: Iterable[dict[str, Any]],
    handoff_payload: dict[str, Any],
    ticket_status: str,
    run_state: str,
    error_message: str | None = None,
) -> None:
    """Persist final sections, run state, handoff, and ticket status atomically."""

    for result in sections:
        department_id = str(result.get("department_id") or "")
        evaluation = dict(result.get("evaluation_result") or {})
        stored = {
            **evaluation,
            "review_status": result.get("review_status"),
            "iterations": int(result.get("iterations") or 0),
            "open_questions": list(result.get("open_questions") or []),
            "reference_sources": list(result.get("reference_sources") or []),
            "history": list(result.get("evaluation_history") or []),
        }
        update_section_response(
            session,
            ticket.id,
            department_id,
            draft_content=str(result.get("draft_content") or ""),
            evaluation_results=stored,
            commit=False,
        )

    run.state = run_state
    run.phase = "done"
    run.handoff_payload = dict(handoff_payload)
    run.error_message = error_message
    run.finished_at = _utcnow()
    run.updated_at = _utcnow()
    ticket.status = ticket_status
    ticket.error_message = error_message
    ticket.updated_at = _utcnow()
    session.add(run)
    session.add(ticket)
    session.commit()