"""DB-owning orchestration for one RFP ticket (runs inside the Celery worker)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from data.pipelines.rfp_intake.flow import run_pipeline
from data.pipelines.rfp_intake.pdf import convert_pdf_to_markdown
from data.pipelines.rfp_intake.settings import (
    relative_to_repo,
    resolve_stored_path,
    ticket_dir,
)
from services.rfp import service, storage
from services.rfp.db import session_scope
from services.rfp.status import ANALYZING

logger = logging.getLogger("nexova.rfp.runner")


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

        logger.info(
            "RFP ticket complete ticket_id=%s departments=%s",
            ticket_id,
            ",".join(section["department_id"] for section in result["sections"]),
        )
        return {
            "ticket_id": str(ticket_uuid),
            "status": "intake_complete",
            "departments": [
                section["department_id"] for section in result["sections"]
            ],
        }
    except Exception as error:  # noqa: BLE001 - status must reflect every failure
        logger.exception("RFP intake failed ticket_id=%s", ticket_id)
        with session_scope() as session:
            service.mark_failed(session, ticket_uuid, error)
        raise
