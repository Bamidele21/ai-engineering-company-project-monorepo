"""Business rules for RFP ticket persistence and status transitions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlmodel import Session, select

from data.pipelines.rfp_intake.departments import department_name, department_owner
from services.rfp import storage
from services.rfp.models import (
    RfpApprovalDecision,
    RfpApprovalRun,
    RfpApprovalTask,
    RfpDepartmentSection,
    RfpFinalDocument,
    RfpMetadata,
    RfpResponseRun,
    RfpTicket,
)
from services.rfp.status import (
    ACTIVE_APPROVAL_RUN_STATES,
    ACTIVE_RESPONSE_RUN_STATES,
    ANALYZING,
    APPROVAL_AWAITING,
    APPROVAL_FAILED,
    APPROVAL_NEEDS_REVIEW,
    APPROVAL_QUEUED,
    APPROVAL_RESUMING,
    APPROVAL_RUNNING,
    APPROVAL_SUCCEEDED,
    DONE,
    DRAFTING,
    DISCARDED,
    FAILED,
    INTAKE_COMPLETE,
    NEEDS_HUMAN_REVIEW,
    RESPONSE_ACTIVE_STATUSES,
    RESPONSE_FAILED,
    RESPONSE_NEEDS_REVIEW,
    RESPONSE_QUEUED,
    RESPONSE_RUNNING,
    RESPONSE_SUCCEEDED,
    UNDER_EVALUATION,
    WAITING_FOR_APPROVAL,
    InvalidStatusTransition,
    can_transition,
)
from data.pipelines.rfp_approval.decisions import DecisionError, normalize_decision

HANDOFF_SCHEMA = "rfp_intake.handoff.v1"
RESPONSE_HANDOFF_SCHEMA = "rfp_response.handoff.v1"
MAX_ERROR_CHARS = 2_000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sanitize_error(error: BaseException) -> str:
    message = f"{type(error).__name__}: {error}".strip()
    return message[:MAX_ERROR_CHARS] or "RFP intake failed"


def _apply_transition(
    ticket: RfpTicket, target: str, *, error_message: str | None = None
) -> None:
    """Mutate a ticket status without committing (caller owns the transaction)."""

    if not can_transition(ticket.status, target):
        raise InvalidStatusTransition(
            f"Cannot move RFP ticket {ticket.id} from {ticket.status} to {target}"
        )
    ticket.status = target
    ticket.updated_at = _utcnow()
    if target == FAILED:
        ticket.error_message = (error_message or "RFP processing failed")[:MAX_ERROR_CHARS]
    elif target in {
        ANALYZING,
        DRAFTING,
        UNDER_EVALUATION,
        NEEDS_HUMAN_REVIEW,
        WAITING_FOR_APPROVAL,
        DONE,
    }:
        ticket.error_message = None


def transition_ticket(
    session: Session,
    ticket: RfpTicket,
    target: str,
    *,
    error_message: str | None = None,
) -> RfpTicket:
    """Apply a lifecycle transition, rejecting anything the lifecycle forbids."""

    _apply_transition(ticket, target, error_message=error_message)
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
    """Mark an active ticket failed without downgrading a terminal result."""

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
    if not can_transition(ticket.status, FAILED):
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
    """Reset a failed/discarded/stale intake ticket so the worker can run it again."""

    if ticket.status == INTAKE_COMPLETE:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} is already complete and must not be reprocessed"
        )
    if ticket.handoff_payload is not None:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} has a completed intake handoff; "
            "use the response retry path instead of an intake reprocess"
        )
    storage.reset_ticket_results(session, ticket)
    if ticket.status != ANALYZING:
        transition_ticket(session, ticket, ANALYZING)
    return ticket


# ---------------------------------------------------------------------------
# Part 2: response runs
# ---------------------------------------------------------------------------


class ResponseRunInProgress(RuntimeError):
    """A response generation run is already active for this ticket."""


def validate_intake_handoff(ticket: RfpTicket) -> dict[str, Any]:
    payload = ticket.handoff_payload
    if not isinstance(payload, dict) or payload.get("schema") != HANDOFF_SCHEMA:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} has no valid {HANDOFF_SCHEMA} handoff"
        )
    if not isinstance(payload.get("departments"), list):
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} has a malformed intake handoff"
        )
    return payload


def start_response_run(
    session: Session,
    ticket: RfpTicket,
    *,
    celery_task_id: str | None = None,
) -> RfpResponseRun:
    """Create a new run, reset response fields, and move the ticket to drafting."""

    validate_intake_handoff(ticket)
    if ticket.status in RESPONSE_ACTIVE_STATUSES:
        raise ResponseRunInProgress(
            f"RFP ticket {ticket.id} already has an active response run"
        )
    allowed = {INTAKE_COMPLETE, NEEDS_HUMAN_REVIEW}
    if ticket.status == FAILED and ticket.handoff_payload is not None:
        allowed.add(FAILED)
    if ticket.status not in allowed:
        raise InvalidStatusTransition(
            f"Cannot start response generation for ticket {ticket.id} "
            f"in status {ticket.status}"
        )

    latest = storage.get_latest_response_run(session, ticket.id)
    if latest is not None and latest.state in ACTIVE_RESPONSE_RUN_STATES:
        raise ResponseRunInProgress(
            f"RFP ticket {ticket.id} already has an active response run"
        )

    storage.reset_response_results(session, ticket.id)
    run = storage.create_response_run(
        session,
        ticket_id=ticket.id,
        state=RESPONSE_QUEUED,
        celery_task_id=celery_task_id,
        commit=False,
    )
    _apply_transition(ticket, DRAFTING)
    session.add(ticket)
    session.commit()
    session.refresh(ticket)
    session.refresh(run)
    return run


def mark_response_run_failed(
    session: Session,
    run: RfpResponseRun,
    error: BaseException | str,
    *,
    ticket: RfpTicket | None = None,
) -> RfpResponseRun:
    message = (
        sanitize_error(error)
        if isinstance(error, BaseException)
        else str(error)[:MAX_ERROR_CHARS]
    )
    run.state = RESPONSE_FAILED
    run.phase = "failed"
    run.error_message = message
    run.finished_at = _utcnow()
    run.updated_at = _utcnow()
    if ticket is None:
        ticket = storage.get_ticket(session, run.ticket_id)
    if ticket is not None and can_transition(ticket.status, FAILED):
        _apply_transition(ticket, FAILED, error_message=message)
        session.add(ticket)
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def build_response_handoff(
    ticket: RfpTicket,
    metadata: RfpMetadata,
    sections: list[dict[str, Any]],
    *,
    section_row_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build the immutable Part 3 handoff snapshot from pipeline sections."""

    section_row_ids = dict(section_row_ids or {})
    needs_review = any(
        section.get("review_status") == "needs_human_review"
        or not (section.get("evaluation_result") or {}).get("overall_pass")
        for section in sections
    )
    if not sections:
        needs_review = True
    response_status = NEEDS_HUMAN_REVIEW if needs_review else UNDER_EVALUATION

    departments: list[dict[str, Any]] = []
    for section in sections:
        department_id = str(section.get("department_id") or "")
        evaluation = dict(section.get("evaluation_result") or {})
        departments.append(
            {
                "department_id": department_id,
                "section_row_id": section_row_ids.get(department_id),
                "department_name": department_name(department_id),
                "owner": str(
                    section.get("owner") or department_owner(department_id)
                ),
                "draft_content": str(section.get("draft_content") or ""),
                "open_questions": list(section.get("open_questions") or []),
                "evaluation_result": evaluation,
                "evaluation_history": list(section.get("evaluation_history") or []),
                "iterations": int(section.get("iterations") or 0),
                "max_iterations": int(evaluation.get("max_attempts") or 0),
                "review_status": section.get("review_status")
                or (
                    "passed"
                    if evaluation.get("overall_pass")
                    else "needs_human_review"
                ),
                "commitments": dict(section.get("commitments") or {}),
                "reference_sources": list(section.get("reference_sources") or []),
                "approval_status": None,
            }
        )

    iterations = [int(section.get("iterations") or 0) for section in sections]
    summary = {
        "departments": len(departments),
        "passed": sum(
            1 for section in departments if section["review_status"] == "passed"
        ),
        "needs_human_review": sum(
            1
            for section in departments
            if section["review_status"] == "needs_human_review"
        ),
        "iterations_total": sum(iterations),
        "iterations_average": (
            round(sum(iterations) / len(iterations), 2) if iterations else 0.0
        ),
    }
    return {
        "schema": RESPONSE_HANDOFF_SCHEMA,
        "ticket_id": str(ticket.id),
        "rfp_id": ticket.rfp_id,
        "status": response_status,
        "source": {
            "intake_handoff_schema": HANDOFF_SCHEMA,
            "intake_handoff_completed_at": (ticket.handoff_payload or {}).get(
                "completed_at"
            ),
        },
        "client": {
            "client_name": metadata.client_name,
            "client_hq": metadata.client_hq,
            "currency": metadata.currency,
        },
        "metadata": {
            "client_name": metadata.client_name,
            "client_hq": metadata.client_hq,
            "currency": metadata.currency,
            "language": metadata.language,
            "services_requested": list(metadata.services_requested),
            "volume": dict(metadata.volume),
        },
        "departments": departments,
        "ticket_needs_human_review": needs_review,
        "all_sections_passed": bool(departments) and not needs_review,
        "summary": summary,
        "currency": metadata.currency,
        "generated_at": _utcnow().isoformat(),
    }


def finalize_response_run(
    session: Session,
    ticket: RfpTicket,
    run: RfpResponseRun,
    *,
    metadata: RfpMetadata,
    sections: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist the final sections, handoff, run state, and ticket status."""

    rows = storage.get_sections(session, ticket.id)
    row_ids = {row.department_id: str(row.id) for row in rows}
    handoff = build_response_handoff(
        ticket, metadata, sections, section_row_ids=row_ids
    )
    needs_review = bool(handoff["ticket_needs_human_review"])
    run_state = RESPONSE_NEEDS_REVIEW if needs_review else RESPONSE_SUCCEEDED
    ticket_status = NEEDS_HUMAN_REVIEW if needs_review else UNDER_EVALUATION
    if ticket.status != ticket_status and not can_transition(
        ticket.status, ticket_status
    ):
        raise InvalidStatusTransition(
            f"Cannot finalize response for ticket {ticket.id} from "
            f"{ticket.status} to {ticket_status}"
        )
    storage.save_response_result(
        session,
        ticket,
        run,
        sections=sections,
        handoff_payload=handoff,
        ticket_status=ticket_status,
        run_state=run_state,
    )
    session.refresh(ticket)
    session.refresh(run)
    return handoff


class ApprovalRunInProgress(RuntimeError):
    """An approval run is already active for this ticket."""


class ApprovalRunBusy(RuntimeError):
    """Another resume is currently claimed for this approval run."""


class ApprovalDecisionConflict(RuntimeError):
    """A decision already exists for this department and revision round."""


APPROVAL_ENTRY_STATUSES = frozenset(
    {UNDER_EVALUATION, NEEDS_HUMAN_REVIEW, FAILED}
)


def validate_response_handoff(
    ticket: RfpTicket, response_run: RfpResponseRun | None
) -> dict[str, Any]:
    """Validate the Part 2 handoff before Part 3 starts."""

    if response_run is None:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} has no persisted response run"
        )
    if response_run.state in ACTIVE_RESPONSE_RUN_STATES:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} still has an active response run"
        )
    payload = response_run.handoff_payload
    if not isinstance(payload, dict) or payload.get("schema") != RESPONSE_HANDOFF_SCHEMA:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} has no valid {RESPONSE_HANDOFF_SCHEMA} handoff"
        )
    departments = payload.get("departments")
    if not isinstance(departments, list) or not departments:
        raise InvalidStatusTransition(
            f"RFP ticket {ticket.id} has no active departments to approve"
        )
    return payload


def _enrich_response_handoff(
    session: Session, ticket: RfpTicket, handoff: dict[str, Any]
) -> dict[str, Any]:
    """Add the Part 1 key aspects and row ids needed by in-loop revisions."""

    enriched = dict(handoff)
    departments: list[dict[str, Any]] = []
    for entry in handoff.get("departments") or []:
        if not isinstance(entry, dict):
            continue
        department = dict(entry)
        department_id = str(department.get("department_id") or "").strip().lower()
        row = storage.get_section(session, ticket.id, department_id)
        if row is not None:
            department.setdefault("key_aspects", dict(row.key_aspects or {}))
            department.setdefault(
                "relevant_extracts", list(row.relevant_extracts or [])
            )
            department.setdefault("open_questions", list(row.open_questions or []))
            department["section_row_id"] = str(row.id)
            department.setdefault("owner", row.owner_name or "")
        departments.append(department)
    enriched["departments"] = departments
    return enriched


def start_approval_run(
    session: Session,
    ticket: RfpTicket,
    *,
    response_run: RfpResponseRun | None = None,
    celery_task_id: str | None = None,
) -> RfpApprovalRun:
    """Create a queued Part 3 run from the persisted Part 2 handoff.

    The ticket status is intentionally not moved to ``waiting_for_approval``
    here: the runner does that only after it observes real pending interrupts,
    so an enqueue failure cannot strand the ticket.
    """

    if ticket.status not in APPROVAL_ENTRY_STATUSES:
        raise InvalidStatusTransition(
            f"Cannot start approvals for ticket {ticket.id} in status {ticket.status}"
        )
    latest = storage.get_latest_approval_run(session, ticket.id)
    if latest is not None and latest.state in ACTIVE_APPROVAL_RUN_STATES:
        raise ApprovalRunInProgress(
            f"RFP ticket {ticket.id} already has an active approval run"
        )
    resolved_response = response_run or storage.get_latest_response_run(
        session, ticket.id
    )
    handoff = validate_response_handoff(ticket, resolved_response)
    enriched = _enrich_response_handoff(session, ticket, handoff)

    storage.reset_approval_results(session, ticket.id)
    run_id = uuid.uuid4()
    run = storage.create_approval_run(
        session,
        ticket_id=ticket.id,
        response_run_id=resolved_response.id,
        thread_id=f"rfp-{ticket.id}:approval:{run_id}",
        handoff_payload=enriched,
        state=APPROVAL_QUEUED,
        celery_task_id=celery_task_id,
        run_id=run_id,
    )
    return run


def record_approval_decision(
    session: Session,
    run: RfpApprovalRun,
    task: RfpApprovalTask,
    *,
    action: str,
    feedback: str,
    actor: dict[str, Any],
    interrupt_id: str | None = None,
) -> RfpApprovalDecision:
    """Persist one human decision and atomically claim the run for resume."""

    if task.run_id != run.id:
        raise InvalidStatusTransition("The approval task does not belong to the run")
    if run.state not in ACTIVE_APPROVAL_RUN_STATES:
        raise InvalidStatusTransition(
            f"Approval run {run.id} is not active (state={run.state})"
        )
    if task.status != "awaiting_approval":
        raise InvalidStatusTransition(
            f"Department {task.department_id} is not awaiting approval "
            f"(status={task.status})"
        )
    try:
        normalized = normalize_decision(
            {
                "action": action,
                "feedback": feedback,
                "actor": actor,
                "approver": actor.get("name") or actor.get("email") or "",
                "approver_user_id": actor.get("user_id"),
                "approver_email": actor.get("email"),
            }
        )
    except DecisionError:
        raise

    locked = session.exec(
        select(RfpApprovalRun)
        .where(RfpApprovalRun.id == run.id)
        .with_for_update()
    ).first()
    if locked is None:
        raise InvalidStatusTransition("The approval run disappeared")
    if locked.active_resume_decision_id is not None:
        raise ApprovalRunBusy(
            "Another approval decision is already being resumed for this run"
        )
    existing = storage.get_approval_decision_for_round(
        session, run.id, task.department_id, task.revision_round
    )
    if existing is not None:
        raise ApprovalDecisionConflict(
            f"A decision already exists for {task.department_id} "
            f"round {task.revision_round}"
        )

    trigger_ids = [
        str(item.get("trigger_id") or "")
        for item in (task.arbitration or [])
        if isinstance(item, dict)
    ]
    try:
        decision = storage.create_approval_decision(
            session,
            run_id=run.id,
            task_id=task.id,
            ticket_id=run.ticket_id,
            department_id=task.department_id,
            revision_round=task.revision_round,
            action=normalized["action"],
            feedback=normalized["feedback"],
            approver_user_id=normalized["approver_user_id"] or None,
            approver_name=normalized["approver"] or str(actor.get("name") or ""),
            approver_email=normalized["approver_email"] or str(actor.get("email") or ""),
            trigger_ids=[value for value in trigger_ids if value],
            interrupt_id=interrupt_id or task.interrupt_id,
            commit=False,
        )
    except Exception as error:  # noqa: BLE001 - unique constraint race
        session.rollback()
        raise ApprovalDecisionConflict(
            "The approval decision was already recorded"
        ) from error

    run.active_resume_decision_id = decision.id
    run.state = APPROVAL_RESUMING
    run.updated_at = _utcnow()
    task.status = "decision_pending"
    task.decision = normalized
    task.updated_at = _utcnow()
    session.add(run)
    session.add(task)
    session.commit()
    session.refresh(decision)
    return decision


def mark_approval_run_failed(
    session: Session,
    run: RfpApprovalRun,
    error: BaseException | str,
    *,
    ticket: RfpTicket | None = None,
) -> RfpApprovalRun:
    message = (
        sanitize_error(error)
        if isinstance(error, BaseException)
        else str(error)[:MAX_ERROR_CHARS]
    )
    run.state = APPROVAL_FAILED
    run.phase = "failed"
    run.error_message = message
    run.active_resume_decision_id = None
    run.finished_at = _utcnow()
    run.updated_at = _utcnow()
    if ticket is None:
        ticket = storage.get_ticket(session, run.ticket_id)
    if ticket is not None and can_transition(ticket.status, FAILED):
        _apply_transition(ticket, FAILED, error_message=message)
        session.add(ticket)
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def finalize_approval_run(
    session: Session,
    ticket: RfpTicket,
    run: RfpApprovalRun,
    *,
    document: dict[str, Any] | None,
    approved_tasks: Iterable[RfpApprovalTask],
    needs_review: bool = False,
    error_message: str | None = None,
) -> RfpFinalDocument | None:
    """Persist the final document and move the run/ticket to their terminal state."""

    tasks = list(approved_tasks)
    saved: RfpFinalDocument | None = None
    for task in tasks:
        if task.status != "approved":
            continue
        decision = task.decision or {}
        approver = str(
            decision.get("approver")
            or decision.get("approver_name")
            or task.owner_name
            or ""
        )
        approved_at = _utcnow()
        raw_decided = str(decision.get("decided_at") or "").strip()
        if raw_decided:
            try:
                approved_at = datetime.fromisoformat(raw_decided)
            except ValueError:
                pass
        storage.update_section_approval(
            session,
            ticket.id,
            task.department_id,
            status="approved",
            approver=approver,
            approved_at=approved_at,
            commit=False,
        )
    if document is not None and not needs_review:
        saved = storage.save_final_document(
            session,
            ticket_id=ticket.id,
            approval_run_id=run.id,
            document=document,
            commit=False,
        )

    run.state = APPROVAL_NEEDS_REVIEW if needs_review else APPROVAL_SUCCEEDED
    run.phase = "finalizing" if needs_review else "done"
    run.active_resume_decision_id = None
    run.error_message = error_message
    run.finished_at = _utcnow()
    run.updated_at = _utcnow()
    target = NEEDS_HUMAN_REVIEW if needs_review else DONE
    if ticket.status != target and can_transition(ticket.status, target):
        _apply_transition(ticket, target, error_message=error_message)
    session.add(run)
    session.add(ticket)
    session.commit()
    session.refresh(run)
    session.refresh(ticket)
    return saved


def approval_state(ticket: RfpTicket, run: RfpApprovalRun | None) -> str:
    """Derive the Part 3 phase from the latest run row, not status alone."""

    if ticket.status == DONE:
        return "complete"
    if run is None:
        if ticket.status in {UNDER_EVALUATION, NEEDS_HUMAN_REVIEW}:
            return "not_started"
        if ticket.status == FAILED:
            return "failed"
        return "unavailable"
    if run.state == APPROVAL_QUEUED:
        return "queued"
    if run.state == APPROVAL_RUNNING:
        return "running"
    if run.state == APPROVAL_AWAITING:
        return "waiting_for_approval"
    if run.state == APPROVAL_RESUMING:
        return "resuming"
    if run.state == APPROVAL_SUCCEEDED:
        return "complete"
    if run.state == APPROVAL_NEEDS_REVIEW:
        return "needs_human_review"
    if run.state == APPROVAL_FAILED:
        return "failed"
    return "unavailable"


def response_state(ticket: RfpTicket, run: RfpResponseRun | None) -> str:
    """Derive the API/UI response phase from the run row, not status alone."""

    if ticket.status == DONE:
        return "complete"
    if ticket.status == DISCARDED:
        return "discarded"
    if run is None:
        if ticket.status == ANALYZING:
            return "pending_intake"
        if ticket.status == INTAKE_COMPLETE:
            # No run row means no task was actually queued (including tickets
            # created before Part 2 existed). Offer the manual action.
            return "not_started"
        if ticket.status == FAILED:
            return "failed"
        if ticket.status == NEEDS_HUMAN_REVIEW:
            return "needs_human_review"
        return "unavailable"
    if run.state == RESPONSE_QUEUED:
        return "queued"
    if run.state == RESPONSE_RUNNING:
        return "running"
    if run.state == RESPONSE_SUCCEEDED:
        return "complete"
    if run.state == RESPONSE_NEEDS_REVIEW:
        return "needs_human_review"
    if run.state == RESPONSE_FAILED:
        return "failed"
    return "unavailable"
