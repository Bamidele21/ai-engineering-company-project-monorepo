"""Storage tests for response runs, per-section updates, and resets."""

from __future__ import annotations

import uuid

from sqlalchemy import inspect
from sqlmodel import Session

from services.rfp import service, storage
from services.rfp.status import (
    INTAKE_COMPLETE,
    NEEDS_HUMAN_REVIEW,
    RESPONSE_SUCCEEDED,
    UNDER_EVALUATION,
)


def _metadata_values():
    return {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "currency": "EUR",
        "services_requested": ["executive search"],
        "departments_needed": ["seleccion"],
        "scope": "Five roles",
        "volume": {"roles": 5},
    }


def _section():
    return {
        "department_id": "seleccion",
        "owner": "Javier Almeida",
        "key_aspects": {"summary": "Executive search", "volume_figures": {"roles": 5}},
        "open_questions": ["Seniority?"],
    }


def _complete_ticket(session: Session):
    ticket_id = uuid.uuid4()
    ticket = storage.create_ticket(
        session,
        ticket_id=ticket_id,
        rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
        source_filename="rfp.pdf",
        raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
    )
    service.mark_intake_complete(
        session,
        ticket,
        metadata_values=_metadata_values(),
        sections=[_section()],
        routing_plan={
            "departments": [{"department_id": "seleccion", "extracts": ["..."]}],
            "unrecognized_departments": [],
            "rationale": "test",
        },
        synthesis={
            "summary": "Ask Javier.",
            "what_to_ask": [
                {
                    "department_id": "seleccion",
                    "owner": "Javier Almeida",
                    "ask": "Role profiles",
                }
            ],
            "coordination_notes": [],
            "unknown_departments": [],
        },
    )
    return ticket


def test_schema_creates_the_response_runs_table(rfp_engine):
    assert "rfp_response_runs" in set(inspect(rfp_engine).get_table_names())


def test_response_run_create_latest_and_batch(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        first = storage.create_response_run(session, ticket_id=ticket.id)
        second = storage.create_response_run(session, ticket_id=ticket.id)

        assert storage.get_response_run(session, first.id) is not None
        latest = storage.get_latest_response_run(session, ticket.id)
        assert latest.id == second.id
        batch = storage.get_latest_response_runs_for_tickets(session, [ticket.id])
        assert batch[ticket.id].id == second.id


def test_update_section_response_preserves_part1_key_aspects(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        updated = storage.update_section_response(
            session,
            ticket.id,
            "seleccion",
            draft_content="Draft",
            evaluation_results={"overall_pass": True},
        )
        assert updated is not None
        assert updated.draft_content == "Draft"
        assert updated.evaluation_results == {"overall_pass": True}
        assert updated.key_aspects["summary"] == "Executive search"
        assert updated.open_questions == ["Seniority?"]


def test_reset_response_results_keeps_sections_and_run_history(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = storage.create_response_run(session, ticket_id=ticket.id)
        storage.update_section_response(
            session,
            ticket.id,
            "seleccion",
            draft_content="Draft",
            evaluation_results={"overall_pass": True},
        )

        storage.reset_response_results(session, ticket.id)

        section = storage.get_sections(session, ticket.id)[0]
        assert section.draft_content is None
        assert section.evaluation_results is None
        assert section.key_aspects["summary"] == "Executive search"
        assert storage.get_response_run(session, run.id) is not None


def test_save_response_result_persists_section_run_and_ticket(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = service.start_response_run(session, ticket)
        section_result = {
            "department_id": "seleccion",
            "draft_content": "Final draft",
            "open_questions": [],
            "evaluation_result": {"overall_pass": True, "max_attempts": 3},
            "evaluation_history": [{"attempt": 1}],
            "iterations": 1,
            "review_status": "passed",
            "reference_sources": [],
        }
        handoff = {"schema": "rfp_response.handoff.v1", "departments": []}

        storage.save_response_result(
            session,
            ticket,
            run,
            sections=[section_result],
            handoff_payload=handoff,
            ticket_status=UNDER_EVALUATION,
            run_state=RESPONSE_SUCCEEDED,
        )

        section = storage.get_sections(session, ticket.id)[0]
        assert section.draft_content == "Final draft"
        assert section.evaluation_results["overall_pass"] is True
        assert section.evaluation_results["iterations"] == 1
        assert ticket.status == UNDER_EVALUATION
        assert run.state == RESPONSE_SUCCEEDED
        assert run.handoff_payload == handoff


def test_reset_ticket_results_deletes_response_runs(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = storage.create_response_run(session, ticket_id=ticket.id)

        storage.reset_ticket_results(session, ticket)

        assert storage.get_response_run(session, run.id) is None
        assert storage.get_sections(session, ticket.id) == []
        assert ticket.status == INTAKE_COMPLETE
