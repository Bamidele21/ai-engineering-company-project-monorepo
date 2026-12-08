"""HTTP endpoints for RFP intake: upload, list, and poll.

This router only triggers the Celery pipeline and reads persisted tickets. All
agent logic lives in ``data/pipelines/rfp_intake``.
"""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlmodel import Session

from data.pipelines.rfp_intake.departments import (
    department_name,
    department_owner,
    ordered_department_ids,
)
from data.pipelines.rfp_intake.settings import (
    max_upload_bytes,
    relative_to_repo,
    stale_after_minutes,
    ticket_dir,
)
from data.pipelines.rfp_response.settings import response_stale_after_minutes
from data.pipelines.rfp_approval.arbitration import arbitration_summary
from data.pipelines.rfp_approval.decisions import DecisionError
from data.pipelines.rfp_approval.settings import stale_after_minutes as approval_stale_after_minutes
from database import get_sql_session
from services.Supply_directory_API.auth.dependencies import get_current_user
from services.rfp import service, storage
from services.rfp.dispatch import (
    enqueue_approval,
    enqueue_approval_resume,
    enqueue_intake,
    enqueue_response,
)
from services.rfp.models import (
    RfpApprovalRun,
    RfpApprovalTask,
    RfpDepartmentSection,
    RfpFinalDocument,
    RfpMetadata,
    RfpResponseRun,
    RfpTicket,
)
from services.rfp.schemas import (
    RfpApprovalAccepted,
    RfpApprovalDecisionAccepted,
    RfpApprovalDecisionRequest,
    RfpApprovalRead,
    RfpApprovalTaskRead,
    RfpFinalDocumentRead,
    RfpMetadataRead,
    RfpResponseAccepted,
    RfpSectionRead,
    RfpTicketAccepted,
    RfpTicketDetail,
    RfpTicketSummary,
)
from services.rfp.status import (
    ACTIVE_APPROVAL_RUN_STATES,
    ACTIVE_RESPONSE_RUN_STATES,
    ALL_STATUSES,
    ANALYZING,
    APPROVAL_AWAITING,
    APPROVAL_FAILED,
    APPROVAL_RUNNING,
    RESPONSE_ACTIVE_STATUSES,
    InvalidStatusTransition,
)

router = APIRouter(prefix="/rfp", tags=["rfp"])

_ALLOWED_CONTENT_TYPES = {
    "",
    "application/pdf",
    "application/x-pdf",
    "application/octet-stream",
    "binary/octet-stream",
}


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _is_stale(
    ticket: RfpTicket,
    response_run: RfpResponseRun | None = None,
    approval_run: RfpApprovalRun | None = None,
) -> bool:
    if ticket.status == ANALYZING:
        threshold = timedelta(minutes=stale_after_minutes())
        return datetime.now(timezone.utc) - _utc(ticket.updated_at) > threshold
    if approval_run is not None and approval_run.state == APPROVAL_RUNNING:
        threshold = timedelta(minutes=approval_stale_after_minutes())
        return datetime.now(timezone.utc) - _utc(approval_run.updated_at) > threshold
    if response_run is not None and response_run.state in ACTIVE_RESPONSE_RUN_STATES:
        threshold = timedelta(minutes=response_stale_after_minutes())
        return datetime.now(timezone.utc) - _utc(response_run.updated_at) > threshold
    if ticket.status in RESPONSE_ACTIVE_STATUSES and response_run is None:
        threshold = timedelta(minutes=response_stale_after_minutes())
        return datetime.now(timezone.utc) - _utc(ticket.updated_at) > threshold
    return False


def _sanitized_filename(filename: str | None) -> str:
    name = Path((filename or "").strip()).name.strip()
    return name[:255]


def _summary(
    ticket: RfpTicket,
    metadata: RfpMetadata | None = None,
    response_run: RfpResponseRun | None = None,
    approval_run: RfpApprovalRun | None = None,
) -> RfpTicketSummary:
    return RfpTicketSummary(
        ticket_id=ticket.id,
        rfp_id=ticket.rfp_id,
        status=ticket.status,
        source_filename=ticket.source_filename,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        client_name=metadata.client_name if metadata else None,
        client_hq=metadata.client_hq if metadata else None,
        departments_needed=list(metadata.departments_needed) if metadata else [],
        error_message=ticket.error_message,
        is_stale=_is_stale(ticket, response_run, approval_run),
        response_state=service.response_state(ticket, response_run),
        approval_state=service.approval_state(ticket, approval_run),
    )


def _section_read(section: RfpDepartmentSection) -> RfpSectionRead:
    return RfpSectionRead(
        department_id=section.department_id,
        department_name=department_name(section.department_id),
        owner=section.owner_name or department_owner(section.department_id),
        key_aspects=dict(section.key_aspects),
        open_questions=list(section.open_questions),
        relevant_extracts=list(section.relevant_extracts),
        rationale=section.rationale,
        draft_content=section.draft_content,
        evaluation_results=section.evaluation_results,
        approval_status=section.approval_status,
        approver=section.approver,
        approved_at=section.approved_at,
    )


def _approval_task_read(
    task: RfpApprovalTask,
    sections_by_department: dict[str, RfpDepartmentSection],
) -> RfpApprovalTaskRead:
    section = sections_by_department.get(task.department_id)
    decision = dict(task.decision or {})
    payload = dict(task.approval_payload or {})
    return RfpApprovalTaskRead(
        task_id=str(task.id),
        department_id=task.department_id,
        department_name=department_name(task.department_id),
        owner=task.owner_name or department_owner(task.department_id),
        status=task.status,
        revision_round=int(task.revision_round or 0),
        interrupt_pending=bool(
            task.interrupt_id and task.status == "awaiting_approval"
        ),
        arbitration=list(task.arbitration or []),
        decision=decision or None,
        approval_payload=payload or None,
        draft_content=task.draft_content,
        evaluation_result=task.evaluation_result,
        commitments=dict(task.commitments or {}),
        approver=str(
            decision.get("approver")
            or decision.get("approver_name")
            or (section.approver if section else "")
            or ""
        )
        or None,
        approved_at=section.approved_at if section else None,
        error=str(payload.get("error") or "") or None,
    )


def _approval_read(
    session: Session,
    ticket: RfpTicket,
    run: RfpApprovalRun | None,
    sections_by_department: dict[str, RfpDepartmentSection],
) -> RfpApprovalRead:
    tasks = (
        storage.get_latest_approval_tasks(session, run.id) if run is not None else []
    )
    conflicts: list[dict] = []
    seen: set[str] = set()
    for task in tasks:
        for conflict in task.arbitration or []:
            if not isinstance(conflict, dict):
                continue
            key = "|".join(
                [
                    str(conflict.get("trigger_id") or ""),
                    ",".join(conflict.get("affected_departments") or []),
                ]
            )
            if key in seen:
                continue
            seen.add(key)
            conflicts.append(dict(conflict))
    document = (
        storage.get_final_document_by_run(session, run.id)
        if run is not None
        else None
    )
    final_document = (
        RfpFinalDocumentRead(
            document_id=str(document.id),
            ticket_id=document.ticket_id,
            currency=document.currency,
            generated_at=document.generated_at,
            content_markdown=document.content_markdown,
            sections=list(document.sections or []),
        )
        if document is not None
        else None
    )
    return RfpApprovalRead(
        run_id=str(run.id) if run is not None else None,
        state=service.approval_state(ticket, run),
        phase=run.phase if run is not None else None,
        thread_id=run.thread_id if run is not None else None,
        pending_departments=list(run.pending_departments or [])
        if run is not None
        else [],
        arbitration=arbitration_summary(conflicts),
        tasks=[
            _approval_task_read(task, sections_by_department) for task in tasks
        ],
        trace=list(run.trace_payload or []) if run is not None else [],
        final_document=final_document,
        error_message=run.error_message if run is not None else None,
    )


@router.post(
    "/tickets",
    response_model=RfpTicketAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_ticket(
    file: UploadFile = File(...),
    session: Session = Depends(get_sql_session),
    current_user=Depends(get_current_user),
) -> RfpTicketAccepted:
    """Stage a PDF, create the ticket, and enqueue the background pipeline."""

    filename = _sanitized_filename(file.filename)
    if not filename:
        raise HTTPException(status_code=400, detail="A PDF file is required.")
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")
    if (file.content_type or "").lower() not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    limit = max_upload_bytes()
    try:
        content = await file.read(limit + 1)
    except Exception as error:  # noqa: BLE001 - translated to a typed HTTP error
        raise HTTPException(
            status_code=400, detail="The uploaded file could not be read."
        ) from error

    if len(content) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"The PDF is too large. The maximum size is {limit} bytes.",
        )
    if not content.strip():
        raise HTTPException(status_code=400, detail="The uploaded PDF is empty.")
    if b"%PDF-" not in content[:1024]:
        raise HTTPException(
            status_code=400, detail="The uploaded file is not a valid PDF."
        )

    ticket_id = uuid.uuid4()
    rfp_id = f"NXV-RFP-{ticket_id.hex[:8].upper()}"
    directory = ticket_dir(str(ticket_id))
    pdf_path = directory / "original.pdf"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(content)
    except OSError as error:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(
            status_code=503, detail="The uploaded PDF could not be stored."
        ) from error

    try:
        ticket = storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=rfp_id,
            source_filename=filename,
            raw_pdf_path=relative_to_repo(pdf_path),
            uploader_user_id=str(getattr(current_user, "id", "") or "") or None,
            celery_task_id=str(ticket_id),
        )
    except Exception as error:  # noqa: BLE001 - never leak database internals
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(
            status_code=503, detail="The RFP ticket could not be created."
        ) from error

    try:
        enqueue_intake(str(ticket_id))
    except Exception as error:  # noqa: BLE001 - ticket must not remain analyzing
        service.mark_failed(session, ticket_id, error)
        raise HTTPException(
            status_code=503,
            detail=(
                "The RFP was stored but could not be queued for analysis. "
                f"Ticket {ticket_id} was marked failed."
            ),
        ) from error

    return RfpTicketAccepted(
        ticket_id=ticket.id,
        rfp_id=ticket.rfp_id,
        status=ticket.status,
        created_at=ticket.created_at,
    )


@router.post(
    "/tickets/{ticket_id}/response",
    response_model=RfpResponseAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_response(
    ticket_id: uuid.UUID,
    session: Session = Depends(get_sql_session),
    _user=Depends(get_current_user),
) -> RfpResponseAccepted:
    """Start (or retry) Part 2 generation for an intake-complete ticket."""

    ticket = storage.get_ticket(session, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="RFP ticket not found.")

    latest = storage.get_latest_response_run(session, ticket.id)
    if latest is not None and latest.state in ACTIVE_RESPONSE_RUN_STATES:
        threshold = timedelta(minutes=response_stale_after_minutes())
        if datetime.now(timezone.utc) - _utc(latest.updated_at) > threshold:
            service.mark_response_run_failed(
                session,
                latest,
                "Stale response run superseded by a new trigger",
                ticket=ticket,
            )
            session.refresh(ticket)

    try:
        run = service.start_response_run(session, ticket)
    except service.ResponseRunInProgress as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidStatusTransition as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    try:
        enqueue_response(str(run.id))
    except Exception as error:  # noqa: BLE001 - ticket must not remain queued
        service.mark_response_run_failed(session, run, error, ticket=ticket)
        raise HTTPException(
            status_code=503,
            detail=(
                "The response run was created but could not be queued; "
                f"ticket {ticket_id} was marked failed."
            ),
        ) from error

    return RfpResponseAccepted(
        ticket_id=ticket.id,
        run_id=run.id,
        status=ticket.status,
        message="Response generation queued.",
    )


@router.get("/tickets", response_model=list[RfpTicketSummary])
def list_tickets(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_sql_session),
    _user=Depends(get_current_user),
) -> list[RfpTicketSummary]:
    """Return newest-first ticket summaries for the Sales dashboard."""

    if status_filter is not None and status_filter not in ALL_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown ticket status filter.")
    tickets = storage.list_tickets(
        session, status=status_filter, limit=limit, offset=offset
    )
    metadata = storage.get_metadata_for_tickets(session, [ticket.id for ticket in tickets])
    runs = storage.get_latest_response_runs_for_tickets(
        session, [ticket.id for ticket in tickets]
    )
    approval_runs = storage.get_latest_approval_runs_for_tickets(
        session, [ticket.id for ticket in tickets]
    )
    return [
        _summary(
            ticket,
            metadata.get(ticket.id),
            runs.get(ticket.id),
            approval_runs.get(ticket.id),
        )
        for ticket in tickets
    ]


@router.get("/tickets/{ticket_id}", response_model=RfpTicketDetail)
def get_ticket(
    ticket_id: uuid.UUID,
    session: Session = Depends(get_sql_session),
    current_user=Depends(get_current_user),
) -> RfpTicketDetail:
    """Return the live ticket, approvals, trace, and final document."""

    ticket = storage.get_ticket(session, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="RFP ticket not found.")

    metadata = storage.get_metadata(session, ticket.id)
    sections = storage.get_sections(session, ticket.id)
    by_department = {section.department_id: section for section in sections}
    ordered = [
        by_department[department_id]
        for department_id in ordered_department_ids(by_department)
        if department_id in by_department
    ]

    handoff = ticket.handoff_payload or {}
    response_run = storage.get_latest_response_run(session, ticket.id)
    approval_run = storage.get_latest_approval_run(session, ticket.id)
    summary = _summary(ticket, metadata, response_run, approval_run)
    return RfpTicketDetail(
        **summary.model_dump(),
        raw_pdf_path=ticket.raw_pdf_path,
        markdown_path=ticket.markdown_path,
        classification=ticket.classification,
        routing_plan=ticket.routing_plan,
        metadata=RfpMetadataRead.model_validate(metadata, from_attributes=True)
        if metadata
        else None,
        sections=[_section_read(section) for section in ordered],
        synthesis=handoff.get("synthesis") if handoff else None,
        handoff_payload=ticket.handoff_payload,
        response_handoff=response_run.handoff_payload if response_run else None,
        response_run_id=str(response_run.id) if response_run else None,
        response_phase=response_run.phase if response_run else None,
        approval=_approval_read(
            session, ticket, approval_run, by_department
        ),
        my_approval_departments=[
            str(value)
            for value in (getattr(current_user, "department_ids", None) or [])
        ],
        can_arbitrate=bool(getattr(current_user, "is_arbiter", False)),
    )


@router.post(
    "/tickets/{ticket_id}/approval",
    response_model=RfpApprovalAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_approval(
    ticket_id: uuid.UUID,
    session: Session = Depends(get_sql_session),
    current_user=Depends(get_current_user),
) -> RfpApprovalAccepted:
    """Start (or retry) Part 3 from the persisted Part 2 handoff."""

    ticket = storage.get_ticket(session, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="RFP ticket not found.")
    try:
        run = service.start_approval_run(session, ticket)
    except service.ApprovalRunInProgress as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidStatusTransition as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    task_id = f"approval-{run.id}"
    try:
        storage.update_approval_run(
            session,
            run,
            celery_task_id=task_id,
            state=run.state,
        )
        enqueue_approval(str(run.id))
    except Exception as error:  # noqa: BLE001 - the ticket must tell the truth
        service.mark_approval_run_failed(session, run, error)
        raise HTTPException(
            status_code=503,
            detail="The approval run could not be queued.",
        ) from error

    return RfpApprovalAccepted(
        ticket_id=ticket.id,
        run_id=run.id,
        approval_state=service.approval_state(ticket, run),
        message="Approval run queued.",
    )


@router.get(
    "/tickets/{ticket_id}/final-document",
    response_model=RfpFinalDocumentRead,
)
def get_final_document(
    ticket_id: uuid.UUID,
    session: Session = Depends(get_sql_session),
    _user=Depends(get_current_user),
) -> RfpFinalDocumentRead:
    """Return the stored final document for a completed ticket."""

    ticket = storage.get_ticket(session, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="RFP ticket not found.")
    run = storage.get_latest_approval_run(session, ticket.id)
    document = (
        storage.get_final_document_by_run(session, run.id) if run is not None else None
    )
    if document is None:
        raise HTTPException(
            status_code=404, detail="The final document is not available yet."
        )
    return RfpFinalDocumentRead(
        document_id=str(document.id),
        ticket_id=document.ticket_id,
        currency=document.currency,
        generated_at=document.generated_at,
        content_markdown=document.content_markdown,
        sections=list(document.sections or []),
    )


@router.post(
    "/tickets/{ticket_id}/approvals/{department_id}",
    response_model=RfpApprovalDecisionAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_approval_decision(
    ticket_id: uuid.UUID,
    department_id: str,
    payload: RfpApprovalDecisionRequest,
    session: Session = Depends(get_sql_session),
    current_user=Depends(get_current_user),
) -> RfpApprovalDecisionAccepted:
    """Record one department owner's decision and resume its branch."""

    ticket = storage.get_ticket(session, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="RFP ticket not found.")
    department = department_id.strip().lower()
    run = storage.get_latest_approval_run(session, ticket.id)
    if run is None or run.state not in ACTIVE_APPROVAL_RUN_STATES:
        raise HTTPException(
            status_code=409, detail="No active approval run for this ticket."
        )
    tasks = {
        task.department_id: task
        for task in storage.get_latest_approval_tasks(session, run.id)
    }
    task = tasks.get(department)
    if task is None or task.status != "awaiting_approval":
        raise HTTPException(
            status_code=409,
            detail=f"Department {department} is not awaiting approval.",
        )

    assigned = {
        str(value) for value in (getattr(current_user, "department_ids", None) or [])
    }
    is_arbiter = bool(getattr(current_user, "is_arbiter", False))
    if department not in assigned and not is_arbiter:
        raise HTTPException(
            status_code=403,
            detail="You are not assigned as an approver for this department.",
        )
    actor = {
        "name": str(getattr(current_user, "email", "") or ""),
        "user_id": str(getattr(current_user, "id", "") or ""),
        "email": str(getattr(current_user, "email", "") or ""),
    }
    try:
        decision = service.record_approval_decision(
            session,
            run,
            task,
            action=payload.action,
            feedback=payload.feedback or "",
            actor=actor,
            interrupt_id=task.interrupt_id,
        )
    except DecisionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (
        service.ApprovalDecisionConflict,
        service.ApprovalRunBusy,
        InvalidStatusTransition,
    ) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    try:
        enqueue_approval_resume(str(run.id), str(task.id))
    except Exception as error:  # noqa: BLE001 - roll back so the owner can retry
        storage.delete_approval_decision(session, decision.id, commit=False)
        run.active_resume_decision_id = None
        task.status = "awaiting_approval"
        task.decision = None
        run.state = APPROVAL_AWAITING
        run.phase = "awaiting_approval"
        session.add(run)
        session.add(task)
        session.commit()
        raise HTTPException(
            status_code=503,
            detail="The approval decision could not be queued.",
        ) from error

    return RfpApprovalDecisionAccepted(
        ticket_id=ticket.id,
        run_id=run.id,
        task_id=task.id,
        department_id=department,
        action=decision.action,
        approval_state=service.approval_state(ticket, run),
        message="Approval decision queued for resume.",
    )
