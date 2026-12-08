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
from services.rfp import service, storage
from services.rfp.db import session_scope
from services.rfp.dispatch import enqueue_response
from services.rfp.progress import ResponseProgressSink
from services.rfp.status import (
    ANALYZING,
    DRAFTING,
    RESPONSE_QUEUED,
    RESPONSE_RUNNING,
    UNDER_EVALUATION,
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
