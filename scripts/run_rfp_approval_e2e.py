"""Reproducible Parts 1 -> 3 RFP workflow with simulated human approvals.

Run from ``backrooms/services`` so the backend environment supplies LangGraph,
SQLModel, and the approval dependencies:

    cd backrooms/services
    uv run python ../../scripts/run_rfp_approval_e2e.py

The script uses an isolated in-memory SQLite database and ``MemorySaver``; no
Supabase connection, Qdrant collection, or LLM credentials are required. It
prints the final document and trace and exits non-zero on any inconsistency.

For a live Postgres/real-LLM run, use the database/API path documented in
``docs/rfp-approval/design.md``.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKROOMS = ROOT / "backrooms"
for candidate in (str(ROOT), str(BACKROOMS)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

os.environ.setdefault("RFP_RESPONSE_KB_ENABLED", "0")
os.environ.setdefault("RFP_APPROVAL_CHECKPOINTER", "memory")
os.environ.setdefault("RFP_APPROVAL_AUTO_START", "0")
os.environ.setdefault("RFP_RESPONSE_MIN_WORDS", "40")
os.environ.setdefault("RFP_APPROVAL_MIN_FEEDBACK_CHARS", "3")

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session  # noqa: E402

from data.pipelines.rfp_intake.flow import run_pipeline  # noqa: E402
from data.pipelines.rfp_response.flow import run_response_pipeline  # noqa: E402
from services.rfp import runner, service, storage  # noqa: E402
from services.rfp.db import session_scope  # noqa: E402

MARKDOWN = """REQUEST FOR PROPOSAL

Vantex Retail Group in Madrid needs an executive search for 5 mid-management
roles within 3 weeks.

The company also needs a quarterly leadership training program for 40
participants.
"""

SELECTION_QUOTE = (
    "Vantex Retail Group in Madrid needs an executive search for 5 "
    "mid-management roles within 3 weeks."
)
TRAINING_QUOTE = (
    "The company also needs a quarterly leadership training program for 40 participants."
)

SELECCION_DRAFT = (
    "We will fill the 5 mid-management roles with a shortlist of qualified "
    "candidates. Our executive search team will map the market, interview a "
    "calibrated shortlist, and present the final candidates to the client. We "
    "commit to a time-to-close of 20 business days. All Nexova engagements "
    "include our standard 90-day satisfaction guarantee. Pricing is quoted in "
    "EUR. We will agree the final role profiles with Javier Almeida before "
    "launching the search. Weekly progress updates keep the client informed "
    "and allow early course correction. The final shortlist will include a "
    "written assessment of each candidate against the agreed profile."
)
CAPACITACION_DRAFT = (
    "The leadership program runs for 8 weeks and starts in 6 weeks. It "
    "combines monthly workshops with practical assignments for the 40 "
    "participants. All Nexova engagements include our standard 90-day "
    "satisfaction guarantee. Pricing is quoted in EUR. Elena Vargas will "
    "confirm the delivery format and the participant list before the first "
    "session. Each module includes a short assessment so the client can see "
    "progress. The programme closes with a practical leadership project and a "
    "written recommendation for each participant."
)


class Part1LLM:
    """Deterministic Part 1 classifier/metadata/orchestrator/worker fake."""

    def complete_json(self, *, purpose, **kwargs):
        if purpose == "classification":
            return {
                "is_rfp": True,
                "confidence": 0.98,
                "reason": "Formal RFP",
                "document_type": "formal_rfp",
                "detected_services": ["seleccion", "capacitacion"],
                "language": "en",
            }
        if purpose == "metadata":
            return {
                "client_name": "Vantex Retail Group",
                "client_hq_raw": "Madrid",
                "services_requested": ["executive search", "corporate training"],
                "scope": "Five roles and a quarterly leadership program",
                "deadline": "August 18, 2026",
                "budget_range": None,
                "volume": {"roles": 5, "training_participants": 40},
                "language": "en",
                "departments_needed": ["seleccion", "capacitacion"],
                "missing_fields": ["budget_range"],
            }
        if purpose == "orchestration":
            return {
                "departments": [
                    {
                        "department_id": "seleccion",
                        "focus": "Executive search",
                        "question_for_owner": "What is the time-to-close?",
                    },
                    {
                        "department_id": "capacitacion",
                        "focus": "Leadership program",
                        "question_for_owner": "What duration and format?",
                    },
                ],
                "unrecognized_departments": [],
                "rationale": "Both services are explicitly requested",
            }
        if purpose == "department_worker:seleccion":
            return {
                "summary": "Executive search for 5 mid-management roles.",
                "what_nexova_needs": ["Role profiles"],
                "volume_figures": {"roles": 5},
                "estimated_effort": "Within 3 weeks",
                "open_questions": ["What seniority mix?"],
                "source_quotes": [SELECTION_QUOTE],
            }
        if purpose == "department_worker:capacitacion":
            return {
                "summary": "Quarterly leadership training for 40 participants.",
                "what_nexova_needs": ["Program duration", "Delivery format"],
                "volume_figures": {"training_participants": 40},
                "estimated_effort": "Quarterly programme",
                "open_questions": ["On-site or remote?"],
                "source_quotes": [TRAINING_QUOTE],
            }
        if purpose == "synthesis":
            return {
                "summary": "Vantex needs selection and training inputs.",
                "what_to_ask": [
                    {
                        "department_id": "seleccion",
                        "owner": "Javier Almeida",
                        "ask": "Role profiles and time-to-close",
                    },
                    {
                        "department_id": "capacitacion",
                        "owner": "Elena Vargas",
                        "ask": "Duration and delivery format",
                    },
                ],
                "coordination_notes": ["Budget range not stated"],
                "unknown_departments": [],
            }
        raise AssertionError(f"Unexpected Part 1 purpose: {purpose}")


class Part2LLM:
    """Deterministic generator/relevance fake for the two Vantex sections."""

    def complete_json(self, *, purpose, **kwargs):
        if purpose == "rfp_response:seleccion":
            return {"content_markdown": SELECCION_DRAFT, "open_questions": []}
        if purpose == "rfp_response:capacitacion":
            return {"content_markdown": CAPACITACION_DRAFT, "open_questions": []}
        if purpose.startswith("rfp_response_relevance:"):
            return {"pass": True, "missing_aspects": [], "notes": "Covered."}
        raise AssertionError(f"Unexpected Part 2 purpose: {purpose}")


def _engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    storage.ensure_rfp_schema(engine)
    return engine


def _assign_approver(task, name: str):
    return {
        "name": name,
        "user_id": name,
        "email": f"{name.lower().replace(' ', '.')}@nexova.test",
    }


def main() -> int:
    engine = _engine()
    import services.rfp.db as rfp_db

    rfp_db.get_engine = lambda: engine  # type: ignore[assignment]
    saver = MemorySaver()
    runner.get_checkpointer = lambda: saver  # type: ignore[assignment]

    ticket_id = uuid.uuid4()
    rfp_id = f"NXV-RFP-{ticket_id.hex[:8].upper()}"
    with Session(engine) as session:
        storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=rfp_id,
            source_filename="nexova-request-1.pdf",
            raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
        )

    intake = run_pipeline(MARKDOWN, ticket_id=str(ticket_id), rfp_id=rfp_id, llm=Part1LLM())
    assert intake["is_rfp"], "Part 1 rejected the sample RFP"
    with Session(engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        service.mark_intake_complete(
            session,
            ticket,
            metadata_values=intake["metadata"],
            sections=intake["sections"],
            routing_plan=intake["routing_plan"],
            synthesis=intake["synthesis"],
        )
        response_run = service.start_response_run(session, ticket)
        response_run_id = response_run.id

    response = run_response_pipeline(
        intake_handoff=ticket.handoff_payload,
        llm=Part2LLM(),
    )
    with Session(engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_response_run(session, response_run_id)
        metadata = storage.get_metadata(session, ticket_id)
        service.finalize_response_run(
            session,
            ticket,
            run,
            metadata=metadata,
            sections=response["sections"],
        )
        response_handoff = run.handoff_payload
        approval_run = service.start_approval_run(
            session, ticket, response_run=run
        )
        approval_run_id = approval_run.id

    result = runner.run_approval(str(approval_run_id))
    assert result["status"] == "waiting_for_approval", result
    pending = set(result["pending_departments"])
    assert pending == {"seleccion", "capacitacion"}, pending

    with Session(engine) as session:
        run = storage.get_approval_run(session, approval_run_id)
        tasks = {
            task.department_id: task
            for task in storage.get_latest_approval_tasks(session, run.id)
        }
        capacitacion = tasks["capacitacion"]
        seleccion = tasks["seleccion"]
        service.record_approval_decision(
            session,
            run,
            capacitacion,
            action="approve",
            feedback="",
            actor=_assign_approver(capacitacion, "Elena Vargas"),
            interrupt_id=capacitacion.interrupt_id,
        )
        capacitacion_id = capacitacion.id
        seleccion_id = seleccion.id

    result = runner.resume_approval(str(approval_run_id), str(capacitacion_id))
    assert result["status"] == "waiting_for_approval", result
    assert result["pending_departments"] == ["seleccion"], result

    with Session(engine) as session:
        run = storage.get_approval_run(session, approval_run_id)
        seleccion = storage.get_approval_task(session, seleccion_id)
        service.record_approval_decision(
            session,
            run,
            seleccion,
            action="approve",
            feedback="",
            actor=_assign_approver(seleccion, "Javier Almeida"),
            interrupt_id=seleccion.interrupt_id,
        )

    result = runner.resume_approval(str(approval_run_id), str(seleccion_id))
    assert result["status"] == "done", result

    with Session(engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        document = storage.get_final_document(session, ticket_id)
        run = storage.get_approval_run(session, approval_run_id)
        assert ticket.status == "done"
        assert document is not None
        assert document.currency == "EUR"
        assert len(document.sections) == 2
        assert "90-day satisfaction guarantee" in document.content_markdown
        assert "20 business days" in document.content_markdown
        assert "24-hour response SLA" not in document.content_markdown

    print("E2E RESULT")
    print(
        json.dumps(
            {
                "ticket_id": str(ticket_id),
                "approval_run_id": str(approval_run_id),
                "ticket_status": ticket.status,
                "approval_state": run.state,
                "approval_trace_nodes": [
                    event.get("node") for event in (run.trace_payload or [])
                ],
                "final_document_currency": document.currency,
                "final_document_sections": [
                    section.get("department_id") for section in document.sections
                ],
            },
            indent=2,
        )
    )
    print("\nFINAL DOCUMENT\n")
    print(document.content_markdown)
    print("\nE2E OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
