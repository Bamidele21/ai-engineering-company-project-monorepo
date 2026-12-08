"""DB-owning orchestration for RFP intake and response (Celery worker)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from data.pipelines.rfp_intake.flow import run_pipeline
from data.pipelines.rfp_intake.pdf import convert_pdf_to_markdown
from data.pipelines.rfp_intake.settings import (
    relative_to_repo,
    resolve_stored_path,
    ticket_dir,
)
from data.pipelines.rfp_response.flow import run_response_pipeline
from data.pipelines.rfp_response.settings import (
    max_runner_attempts,
    response_auto_start,
)
from data.pipelines.rfp_approval.flow import (
    build_config as build_approval_config,
    initial_state as approval_initial_state,
    resume_command as approval_resume_command,
)
from data.pipelines.rfp_approval.graph import build_graph as build_approval_graph
from data.pipelines.rfp_approval.settings import (
    approval_auto_start,
    max_runner_attempts as approval_max_runner_attempts,
)
from services.realtime.events import publish_rfp_ticket_created
from services.rfp import service, storage
from services.rfp.checkpointer import get_checkpointer
from services.rfp.db import session_scope
from services.rfp.dispatch import enqueue_approval, enqueue_response
from services.rfp.progress import ResponseProgressSink
from services.rfp.status import (
    ANALYZING,
    APPROVAL_AWAITING,
    APPROVAL_FAILED,
    APPROVAL_QUEUED,
    APPROVAL_RESUMING,
    APPROVAL_RUNNING,
    DRAFTING,
    NEEDS_HUMAN_REVIEW,
    RESPONSE_QUEUED,
    RESPONSE_RUNNING,
    UNDER_EVALUATION,
    WAITING_FOR_APPROVAL,
    can_transition,
)

logger = logging.getLogger("nexova.rfp.runner")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _skip(ticket, ticket_id: str) -> dict[str, Any]:
    return {
        "ticket_id": ticket_id,
        "status": ticket.status if ticket is not None else None,
        "skipped": True,
    }


def run_intake(ticket_id: str) -> dict[str, Any]:
    """Convert, analyse, and persist one ticket. Re-raises on terminal failure."""

    ticket_uuid = uuid.UUID(str(ticket_id))
    with session_scope() as session:
        ticket = storage.get_ticket(session, ticket_uuid)
        if ticket is None:
            raise LookupError(f"RFP ticket {ticket_id} does not exist")
        if ticket.status != ANALYZING:
            return _skip(ticket, str(ticket_uuid))
        pdf_path = resolve_stored_path(ticket.raw_pdf_path)
        rfp_id = ticket.rfp_id
        created_at = ticket.created_at

    def _notify_valid_rfp(payload: dict[str, Any]) -> None:
        """Best-effort realtime notification once the RFP is accepted."""

        metadata = dict(payload.get("metadata") or {})
        services = metadata.get("services_requested") or []
        if isinstance(services, str):
            services = [services]
        client_name = metadata.get("client_name")
        client_hq = metadata.get("client_hq")
        publish_rfp_ticket_created(
            ticket_id=str(ticket_uuid),
            rfp_id=rfp_id,
            client_name=client_name if isinstance(client_name, str) else None,
            client_hq=client_hq if isinstance(client_hq, str) else None,
            services_requested=[str(item) for item in services],
            status=ANALYZING,
            created_at=created_at,
        )

    try:
        markdown = convert_pdf_to_markdown(pdf_path)
        markdown_path = ticket_dir(str(ticket_uuid)) / "document.md"
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(markdown, encoding="utf-8")
        with session_scope() as session:
            ticket = storage.get_ticket(session, ticket_uuid)
            if ticket is None or ticket.status != ANALYZING:
                return _skip(ticket, str(ticket_uuid))
            storage.set_markdown_path(
                session, ticket, relative_to_repo(markdown_path)
            )

        result = run_pipeline(
            markdown,
            ticket_id=str(ticket_uuid),
            rfp_id=rfp_id,
            on_valid_rfp=_notify_valid_rfp,
        )

        if not result["is_rfp"]:
            with session_scope() as session:
                ticket = storage.get_ticket(session, ticket_uuid)
                if ticket is None or ticket.status != ANALYZING:
                    return _skip(ticket, str(ticket_uuid))
                service.mark_discarded(session, ticket, result["classification"])
            logger.info("RFP ticket discarded ticket_id=%s", ticket_id)
            return {
                "ticket_id": str(ticket_uuid),
                "status": "discarded",
                "is_rfp": False,
            }

        readability = dict(result["readability"])
        metadata_values = dict(result["metadata"])
        metadata_values["readability"] = readability
        metadata_values["word_count"] = int(readability.get("word_count", 0))
        metadata_values["estimated_tokens"] = int(
            readability.get("estimated_tokens", 0)
        )
        metadata_values["departments_needed"] = [
            section["department_id"] for section in result["sections"]
        ]

        response_run_id: str | None = None
        response_enqueued = False
        with session_scope() as session:
            ticket = storage.get_ticket(session, ticket_uuid)
            if ticket is None or ticket.status != ANALYZING:
                return _skip(ticket, str(ticket_uuid))
            storage.save_classification(session, ticket, result["classification"])
            service.mark_intake_complete(
                session,
                ticket,
                metadata_values=metadata_values,
                sections=result["sections"],
                routing_plan=result["routing_plan"],
                synthesis=result["synthesis"],
            )
            if response_auto_start():
                try:
                    run = service.start_response_run(session, ticket)
                    response_run_id = str(run.id)
                except Exception:  # noqa: BLE001 - intake itself succeeded
                    logger.exception(
                        "RFP response auto-start failed ticket_id=%s", ticket_id
                    )

        if response_run_id is not None:
            try:
                enqueue_response(response_run_id)
                response_enqueued = True
            except Exception as error:  # noqa: BLE001 - ticket must tell the truth
                logger.exception(
                    "RFP response enqueue failed ticket_id=%s run_id=%s",
                    ticket_id,
                    response_run_id,
                )
                with session_scope() as session:
                    run = storage.get_response_run(session, response_run_id)
                    if run is not None:
                        service.mark_response_run_failed(session, run, error)

        logger.info(
            "RFP ticket complete ticket_id=%s departments=%s response_run=%s",
            ticket_id,
            ",".join(section["department_id"] for section in result["sections"]),
            response_run_id,
        )
        if response_run_id is not None:
            final_status = "drafting" if response_enqueued else "failed"
        else:
            final_status = "intake_complete"
        return {
            "ticket_id": str(ticket_uuid),
            "status": final_status,
            "departments": [
                section["department_id"] for section in result["sections"]
            ],
            "response_run_id": response_run_id,
            "response_state": (
                "queued"
                if response_enqueued
                else ("failed" if response_run_id else None)
            ),
        }
    except Exception as error:  # noqa: BLE001 - status must reflect every failure
        logger.exception("RFP intake failed ticket_id=%s", ticket_id)
        with session_scope() as session:
            service.mark_failed(session, ticket_uuid, error)
        raise


def run_response(run_id: str) -> dict[str, Any]:
    """Generate and evaluate the proposal sections for one response run."""

    run_uuid = uuid.UUID(str(run_id))
    ticket_uuid: uuid.UUID | None = None
    try:
        with session_scope() as session:
            run = storage.get_response_run(session, run_uuid)
            if run is None:
                raise LookupError(f"RFP response run {run_id} does not exist")
            if run.state not in {RESPONSE_QUEUED, RESPONSE_RUNNING}:
                return {
                    "run_id": str(run_uuid),
                    "status": run.state,
                    "skipped": True,
                }
            ticket = storage.get_ticket(session, run.ticket_id)
            if ticket is None:
                raise LookupError(
                    f"RFP ticket {run.ticket_id} for response run {run_id} does not exist"
                )
            ticket_uuid = ticket.id
            if int(run.runner_attempts or 0) >= max_runner_attempts():
                service.mark_response_run_failed(
                    session,
                    run,
                    "Response runner attempt limit reached",
                    ticket=ticket,
                )
                return {
                    "run_id": str(run_uuid),
                    "status": "failed",
                    "skipped": True,
                }

            handoff = service.validate_intake_handoff(ticket)
            storage.reset_response_results(session, ticket.id)
            if ticket.status == UNDER_EVALUATION and can_transition(
                ticket.status, DRAFTING
            ):
                service.transition_ticket(session, ticket, DRAFTING)
            run = storage.update_response_run(
                session,
                run,
                state=RESPONSE_RUNNING,
                phase="drafting",
                started_at=run.started_at or _utcnow(),
                runner_attempts=int(run.runner_attempts or 0) + 1,
            )

        result = run_response_pipeline(
            handoff,
            progress=ResponseProgressSink(run_uuid),
        )

        with session_scope() as session:
            ticket = storage.get_ticket(session, ticket_uuid)
            run = storage.get_response_run(session, run_uuid)
            metadata = storage.get_metadata(session, ticket_uuid)
            if ticket is None or run is None or metadata is None:
                raise LookupError(
                    f"RFP ticket/run/metadata disappeared for run {run_id}"
                )
            service.finalize_response_run(
                session,
                ticket,
                run,
                metadata=metadata,
                sections=result["sections"],
            )
            response_state = service.response_state(ticket, run)
            ticket_status = ticket.status

        approval_run_id: str | None = None
        approval_enqueued = False
        if approval_auto_start():
            try:
                with session_scope() as session:
                    ticket = storage.get_ticket(session, ticket_uuid)
                    response_run = storage.get_response_run(session, run_uuid)
                    if ticket is None or response_run is None:
                        raise LookupError(
                            f"Ticket/response run disappeared for {run_id}"
                        )
                    approval_run = service.start_approval_run(
                        session, ticket, response_run=response_run
                    )
                    approval_run_id = str(approval_run.id)
            except Exception:  # noqa: BLE001 - Part 2 itself succeeded
                logger.exception(
                    "RFP approval auto-start failed ticket_id=%s run_id=%s",
                    ticket_uuid,
                    run_id,
                )

        if approval_run_id is not None:
            try:
                enqueue_approval(approval_run_id)
                approval_enqueued = True
            except Exception as error:  # noqa: BLE001 - ticket must tell the truth
                logger.exception(
                    "RFP approval enqueue failed ticket_id=%s approval_run_id=%s",
                    ticket_uuid,
                    approval_run_id,
                )
                with session_scope() as session:
                    approval_run = storage.get_approval_run(
                        session, approval_run_id
                    )
                    if approval_run is not None:
                        service.mark_approval_run_failed(
                            session, approval_run, error
                        )

        logger.info(
            "RFP response complete run_id=%s ticket_id=%s status=%s sections=%s "
            "needs_review=%s",
            run_id,
            ticket_uuid,
            ticket_status,
            ",".join(section["department_id"] for section in result["sections"]),
            result.get("ticket_needs_human_review"),
        )
        return {
            "run_id": str(run_uuid),
            "ticket_id": str(ticket_uuid),
            "status": ticket_status,
            "response_state": response_state,
            "sections": [section["department_id"] for section in result["sections"]],
            "approval_run_id": approval_run_id,
            "approval_state": (
                "queued"
                if approval_enqueued
                else ("failed" if approval_run_id else None)
            ),
        }
    except Exception as error:  # noqa: BLE001 - status must reflect every failure
        logger.exception(
            "RFP response failed run_id=%s ticket_id=%s", run_id, ticket_uuid
        )
        with session_scope() as session:
            run = storage.get_response_run(session, run_uuid)
            if run is not None:
                service.mark_response_run_failed(session, run, error)
        raise


# ---------------------------------------------------------------------------
# Part 3: approval runner and resume runner
# ---------------------------------------------------------------------------


def _merge_trace(
    existing: list[dict[str, Any]] | None,
    incoming: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in list(existing or []) + list(incoming or []):
        if not isinstance(entry, dict):
            continue
        event_id = str(entry.get("event_id") or "").strip()
        if not event_id:
            event_id = f"event-{len(merged)}"
        if event_id in seen:
            continue
        seen.add(event_id)
        merged.append(dict(entry))
    return merged


def _interrupt_trace_event(
    ticket_id: str,
    department_id: str,
    revision_round: int,
    interrupt_id: str,
) -> dict[str, Any]:
    return {
        "event_id": f"{ticket_id}:{department_id}:interrupt:{interrupt_id}",
        "node": "interrupt",
        "agent": "human-approver",
        "department_id": department_id,
        "revision": revision_round,
        "input": {},
        "output": {"interrupt_id": interrupt_id, "status": "waiting_for_human"},
        "timestamp": _utcnow().isoformat(),
        "status": "waiting",
    }


def _snapshot_payload(
    graph: Any, config: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return parent state values and pending interrupts with stable ids."""

    snapshot = graph.get_state(config)
    values = dict(snapshot.values or {})
    pending: list[dict[str, Any]] = []
    for task in snapshot.tasks:
        for intr in task.interrupts:
            value = dict(intr.value) if isinstance(intr.value, dict) else {}
            pending.append({"id": intr.id, "payload": value})
    return values, pending


def _persist_approval_snapshot(
    session: Any,
    ticket: Any,
    run: Any,
    graph: Any,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Persist tasks/trace/section approvals from one graph invocation."""

    values, pending = _snapshot_payload(graph, config)
    trace = _merge_trace(run.trace_payload, values.get("trace") or [])
    ticket_id = str(ticket.id)
    pending_departments: list[str] = []

    for item in pending:
        interrupt_id = str(item["id"])
        payload = dict(item["payload"] or {})
        department_id = str(payload.get("department_id") or "").strip().lower()
        if not department_id:
            continue
        revision_round = int(payload.get("revision_round") or 0)
        pending_departments.append(department_id)
        trace = _merge_trace(trace, payload.get("trace") or [])
        trace = _merge_trace(
            trace,
            [
                _interrupt_trace_event(
                    ticket_id, department_id, revision_round, interrupt_id
                )
            ],
        )
        storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket.id,
            department_id=department_id,
            revision_round=revision_round,
            status="awaiting_approval",
            interrupt_id=interrupt_id,
            owner_name=str(payload.get("owner") or ""),
            approval_payload=payload,
            draft_content=str(payload.get("draft_content") or ""),
            evaluation_result=dict(payload.get("evaluation_result") or {}),
            commitments=dict(payload.get("commitments") or {}),
            arbitration=list(payload.get("arbitration") or []),
            section_row_id=payload.get("section_row_id"),
            commit=False,
        )

    results = dict(values.get("results") or {})
    for department_id, raw_result in results.items():
        if not isinstance(raw_result, dict):
            continue
        department_id = str(department_id or "").strip().lower()
        revision_round = int(raw_result.get("revision_round") or 0)
        status = str(
            raw_result.get("approval_status")
            or raw_result.get("outcome")
            or "needs_human_review"
        )
        if status not in {"approved", "rejected", "needs_human_review"}:
            status = "needs_human_review"
        decision = dict(raw_result.get("decision") or {})
        storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket.id,
            department_id=department_id,
            revision_round=revision_round,
            status=status,
            owner_name=str(raw_result.get("owner") or ""),
            approval_payload=dict(raw_result),
            draft_content=str(raw_result.get("draft_content") or ""),
            evaluation_result=dict(raw_result.get("evaluation_result") or {}),
            commitments=dict(raw_result.get("commitments") or {}),
            arbitration=list(raw_result.get("arbitration") or []),
            decision=decision or None,
            section_row_id=raw_result.get("section_row_id"),
            commit=False,
        )
        if status == "approved":
            approved_at: datetime | None = _utcnow()
            raw_decided = str(decision.get("decided_at") or "").strip()
            if raw_decided:
                try:
                    approved_at = datetime.fromisoformat(raw_decided)
                except ValueError:
                    pass
            storage.update_section_approval(
                session,
                ticket.id,
                department_id,
                status="approved",
                approver=str(
                    decision.get("approver")
                    or decision.get("approver_name")
                    or raw_result.get("approver")
                    or ""
                ),
                approved_at=approved_at,
                commit=False,
            )
        else:
            storage.update_section_approval(
                session,
                ticket.id,
                department_id,
                status=status,
                approver=str(raw_result.get("arbiter") or "") or None,
                approved_at=None,
                commit=False,
            )

    run.trace_payload = trace
    run.pending_departments = pending_departments
    run.active_resume_decision_id = None
    run.updated_at = _utcnow()
    session.add(run)

    if pending:
        run.state = APPROVAL_AWAITING
        run.phase = "awaiting_approval"
        session.add(run)
        session.commit()
        if ticket.status != WAITING_FOR_APPROVAL and can_transition(
            ticket.status, WAITING_FOR_APPROVAL
        ):
            service.transition_ticket(session, ticket, WAITING_FOR_APPROVAL)
        return {
            "run_id": str(run.id),
            "status": "waiting_for_approval",
            "pending_departments": pending_departments,
        }

    result = dict(values.get("result") or {})
    outcome = str(result.get("outcome") or values.get("outcome") or "")
    document = values.get("final_document") or result.get("final_document")
    approved_tasks = []
    for department_id, raw_result in results.items():
        if not isinstance(raw_result, dict):
            continue
        if raw_result.get("approval_status") != "approved":
            continue
        task = storage.get_approval_task_for_round(
            session,
            run.id,
            str(department_id or "").strip().lower(),
            int(raw_result.get("revision_round") or 0),
        )
        if task is not None:
            approved_tasks.append(task)

    if ticket.status != WAITING_FOR_APPROVAL and can_transition(
        ticket.status, WAITING_FOR_APPROVAL
    ):
        service.transition_ticket(session, ticket, WAITING_FOR_APPROVAL)
    needs_review = outcome != "completed" or not isinstance(document, dict)
    error_message = "" if not needs_review else str(
        result.get("error")
        or f"Approval outcome: {outcome or 'unknown'}"
    )[: service.MAX_ERROR_CHARS]
    service.finalize_approval_run(
        session,
        ticket,
        run,
        document=document if not needs_review else None,
        approved_tasks=approved_tasks,
        needs_review=needs_review,
        error_message=error_message or None,
    )
    return {
        "run_id": str(run.id),
        "status": "needs_human_review" if needs_review else "done",
        "outcome": outcome,
        "final_document": bool(document) and not needs_review,
    }


def run_approval(run_id: str) -> dict[str, Any]:
    """Run the initial Part 3 graph until it pauses for human approvals."""

    run_uuid = uuid.UUID(str(run_id))
    try:
        with session_scope() as session:
            run = storage.get_approval_run(session, run_uuid)
            if run is None:
                raise LookupError(f"RFP approval run {run_id} does not exist")
            if run.state not in {APPROVAL_QUEUED, APPROVAL_RUNNING}:
                return {
                    "run_id": str(run_uuid),
                    "status": run.state,
                    "skipped": True,
                }
            ticket = storage.get_ticket(session, run.ticket_id)
            if ticket is None:
                raise LookupError(
                    f"RFP ticket {run.ticket_id} for approval run {run_id} does not exist"
                )
            if int(run.runner_attempts or 0) >= approval_max_runner_attempts():
                service.mark_approval_run_failed(
                    session,
                    run,
                    "Approval runner attempt limit reached",
                    ticket=ticket,
                )
                return {
                    "run_id": str(run_uuid),
                    "status": "failed",
                    "skipped": True,
                }
            handoff = run.handoff_payload
            if not isinstance(handoff, dict):
                raise LookupError(f"Approval run {run_id} has no handoff snapshot")
            run = storage.update_approval_run(
                session,
                run,
                state=APPROVAL_RUNNING,
                phase="arbitrating",
                started_at=run.started_at or _utcnow(),
                runner_attempts=int(run.runner_attempts or 0) + 1,
            )
            ticket_uuid = ticket.id
            thread_id = run.thread_id

        graph = build_approval_graph(None, checkpointer=get_checkpointer())
        config = build_approval_config(thread_id)
        graph.invoke(approval_initial_state(handoff), config=config)

        with session_scope() as session:
            run = storage.get_approval_run(session, run_uuid)
            ticket = storage.get_ticket(session, ticket_uuid)
            if run is None or ticket is None:
                raise LookupError(
                    f"Approval run/ticket disappeared for run {run_id}"
                )
            summary = _persist_approval_snapshot(
                session, ticket, run, graph, config
            )

        logger.info(
            "RFP approval paused/completed run_id=%s ticket_id=%s status=%s "
            "pending=%s",
            run_id,
            ticket_uuid,
            summary.get("status"),
            ",".join(summary.get("pending_departments") or []),
        )
        return {"run_id": str(run_uuid), "ticket_id": str(ticket_uuid), **summary}
    except Exception as error:  # noqa: BLE001 - status must reflect every failure
        logger.exception(
            "RFP approval failed run_id=%s", run_id
        )
        with session_scope() as session:
            run = storage.get_approval_run(session, run_uuid)
            if run is not None:
                service.mark_approval_run_failed(session, run, error)
        raise


def resume_approval(run_id: str, task_id: str) -> dict[str, Any]:
    """Resume one department's pending interrupt with a persisted decision."""

    run_uuid = uuid.UUID(str(run_id))
    task_uuid = uuid.UUID(str(task_id))
    try:
        with session_scope() as session:
            run = storage.get_approval_run(session, run_uuid)
            task = storage.get_approval_task(session, task_uuid)
            if run is None or task is None:
                raise LookupError(
                    f"Approval run/task {run_id}/{task_id} does not exist"
                )
            if task.run_id != run.id:
                raise LookupError("Approval task does not belong to the run")
            decision = None
            if run.active_resume_decision_id is not None:
                decision = storage.get_approval_decision(
                    session, run.active_resume_decision_id
                )
            if decision is None:
                decision = storage.get_approval_decision_for_round(
                    session,
                    run.id,
                    task.department_id,
                    task.revision_round,
                )
            if decision is None:
                raise LookupError(
                    f"No approval decision exists for {task.department_id} "
                    f"round {task.revision_round}"
                )
            if decision.consumed_at is not None:
                return {
                    "run_id": str(run_uuid),
                    "task_id": str(task_uuid),
                    "status": "already_consumed",
                    "skipped": True,
                }
            ticket = storage.get_ticket(session, run.ticket_id)
            if ticket is None:
                raise LookupError(f"RFP ticket {run.ticket_id} does not exist")
            if task.interrupt_id is None:
                raise LookupError(
                    f"Approval task {task_id} has no pending interrupt id"
                )
            interrupt_id = task.interrupt_id
            thread_id = run.thread_id
            ticket_uuid = ticket.id
            decision_payload = {
                "action": decision.action,
                "feedback": decision.feedback,
                "approver": decision.approver_name,
                "approver_user_id": decision.approver_user_id,
                "approver_email": decision.approver_email,
                "decided_at": decision.created_at.isoformat()
                if decision.created_at
                else "",
                "actor": {
                    "name": decision.approver_name,
                    "user_id": decision.approver_user_id,
                    "email": decision.approver_email,
                },
            }
            run = storage.update_approval_run(
                session,
                run,
                state=APPROVAL_RUNNING,
                phase="resuming",
                started_at=run.started_at or _utcnow(),
                runner_attempts=int(run.runner_attempts or 0) + 1,
            )
            decision_uuid = decision.id
            task_uuid = task.id

        graph = build_approval_graph(None, checkpointer=get_checkpointer())
        config = build_approval_config(thread_id)
        graph.invoke(
            approval_resume_command(interrupt_id, decision_payload), config=config
        )

        with session_scope() as session:
            run = storage.get_approval_run(session, run_uuid)
            ticket = storage.get_ticket(session, ticket_uuid)
            task = storage.get_approval_task(session, task_uuid)
            decision = storage.get_approval_decision(session, decision_uuid)
            if run is None or ticket is None or task is None:
                raise LookupError(
                    f"Approval run/ticket/task disappeared for run {run_id}"
                )
            summary = _persist_approval_snapshot(
                session, ticket, run, graph, config
            )
            decision = storage.get_approval_decision(session, decision_uuid)
            if decision is not None:
                decision.consumed_at = _utcnow()
                session.add(decision)
                session.commit()

        logger.info(
            "RFP approval resumed run_id=%s task_id=%s status=%s pending=%s",
            run_id,
            task_id,
            summary.get("status"),
            ",".join(summary.get("pending_departments") or []),
        )
        return {
            "run_id": str(run_uuid),
            "ticket_id": str(ticket_uuid),
            "task_id": str(task_uuid),
            **summary,
        }
    except Exception as error:  # noqa: BLE001 - release the claim and retry later
        logger.exception(
            "RFP approval resume failed run_id=%s task_id=%s", run_id, task_id
        )
        with session_scope() as session:
            run = storage.get_approval_run(session, run_uuid)
            task = storage.get_approval_task(session, task_uuid)
            if run is not None:
                run.active_resume_decision_id = None
                if run.pending_departments:
                    run.state = APPROVAL_AWAITING
                    run.phase = "awaiting_approval"
                else:
                    run.state = APPROVAL_FAILED
                    run.phase = "failed"
                run.updated_at = _utcnow()
                session.add(run)
            if task is not None and task.status == "decision_pending":
                task.status = "awaiting_approval"
                task.updated_at = _utcnow()
                session.add(task)
            session.commit()
        raise
