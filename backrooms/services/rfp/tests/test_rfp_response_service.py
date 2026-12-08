"""Tests for Part 2 run persistence, handoff building, and status semantics."""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session

from services.rfp import service, storage
from services.rfp.status import (
    DRAFTING,
    FAILED,
    INTAKE_COMPLETE,
    NEEDS_HUMAN_REVIEW,
    RESPONSE_FAILED,
    RESPONSE_NEEDS_REVIEW,
    RESPONSE_QUEUED,
    RESPONSE_RUNNING,
    RESPONSE_SUCCEEDED,
    UNDER_EVALUATION,
    InvalidStatusTransition,
)


def _ticket(session: Session):
    ticket_id = uuid.uuid4()
    return storage.create_ticket(
        session,
        ticket_id=ticket_id,
        rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
        source_filename="rfp.pdf",
        raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
    )


def _metadata_values():
    return {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "client_hq_raw": "Madrid",
        "currency": "EUR",
        "services_requested": ["executive search"],
        "departments_needed": ["seleccion"],
        "language": "es",
        "scope": "Five mid-management roles",
        "volume": {"roles": 5},
        "missing_fields": [],
        "readability": {"word_count": 200, "metrics_available": True},
        "word_count": 200,
        "estimated_tokens": 50,
    }


def _section():
    return {
        "department_id": "seleccion",
        "owner": "Javier Almeida",
        "key_aspects": {
            "summary": "Executive search for 5 roles",
            "what_nexova_needs": ["Role profiles"],
            "volume_figures": {"roles": 5},
        },
        "open_questions": ["What seniority mix?"],
        "relevant_extracts": ["Búsqueda ejecutiva para 5 posiciones"],
    }


def _complete_ticket(session: Session, *, departments=None):
    ticket = _ticket(session)
    service.mark_intake_complete(
        session,
        ticket,
        metadata_values=_metadata_values(),
        sections=[_section()] if departments is None else departments,
        routing_plan={
            "departments": (
                [{"department_id": "seleccion", "extracts": ["..."]}]
                if departments is None
                else [
                    {"department_id": entry["department_id"], "extracts": ["..."]}
                    for entry in departments
                ]
            ),
            "unrecognized_departments": [],
            "rationale": "test",
        },
        synthesis={
            "summary": "Ask Javier Almeida for role profiles.",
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


def _section_result(*, passed: bool, department_id: str = "seleccion"):
    evaluation = {
        "section_id": f"t-1:{department_id}",
        "department_id": department_id,
        "attempt": 1,
        "max_attempts": 3,
        "readability": {"pass": passed, "score": 60.0, "details": {}},
        "relevance": {
            "pass": passed,
            "missing_aspects": [] if passed else ["the pricing basis"],
        },
        "compliance": {
            "pass": passed,
            "rule_ids": ["satisfaction-guarantee-90d", "currency-by-hq"],
            "violations": (
                []
                if passed
                else [{"rule_id": "currency-by-hq", "message": "Use EUR only."}]
            ),
            "commitments": {"currency": "EUR"},
        },
        "overall_pass": passed,
        "feedback_for_generator": "" if passed else "Fix the currency.",
        "review_status": "passed" if passed else "needs_human_review",
    }
    return {
        "department_id": department_id,
        "department_name": "Talent Selection Operations",
        "owner": "Javier Almeida",
        "draft_content": "Draft section content.",
        "open_questions": [],
        "evaluation_result": evaluation,
        "evaluation_history": [evaluation],
        "iterations": 1,
        "review_status": "passed" if passed else "needs_human_review",
        "reference_sources": [],
        "commitments": {"currency": "EUR"},
    }


def test_intake_complete_without_a_run_is_not_started(rfp_engine, monkeypatch):
    monkeypatch.setenv("RFP_RESPONSE_AUTO_START", "1")
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        # No run row means no task was queued; do not claim it is running.
        assert service.response_state(ticket, None) == "not_started"


def test_start_response_run_creates_run_and_moves_to_drafting(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        assert ticket.status == INTAKE_COMPLETE

        run = service.start_response_run(session, ticket)

        assert run.state == RESPONSE_QUEUED
        assert ticket.status == DRAFTING
        assert service.response_state(ticket, run) == "queued"
        assert ticket.handoff_payload["schema"] == "rfp_intake.handoff.v1"


def test_start_response_rejects_an_active_run(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        service.start_response_run(session, ticket)
        with pytest.raises(service.ResponseRunInProgress):
            service.start_response_run(session, ticket)


def test_start_response_requires_the_intake_handoff(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        with pytest.raises(InvalidStatusTransition):
            service.start_response_run(session, ticket)


def test_finalize_all_passed_sets_under_evaluation_and_stores_handoff(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = service.start_response_run(session, ticket)
        metadata = storage.get_metadata(session, ticket.id)

        handoff = service.finalize_response_run(
            session,
            ticket,
            run,
            metadata=metadata,
            sections=[_section_result(passed=True)],
        )

        assert ticket.status == UNDER_EVALUATION
        assert run.state == RESPONSE_SUCCEEDED
        assert service.response_state(ticket, run) == "complete"
        assert handoff["schema"] == "rfp_response.handoff.v1"
        assert handoff["all_sections_passed"] is True
        assert handoff["departments"][0]["draft_content"] == "Draft section content."
        assert handoff["departments"][0]["review_status"] == "passed"
        section = storage.get_sections(session, ticket.id)[0]
        assert section.draft_content == "Draft section content."
        assert section.evaluation_results["overall_pass"] is True


def test_finalize_exhausted_section_keeps_draft_and_marks_review(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = service.start_response_run(session, ticket)
        metadata = storage.get_metadata(session, ticket.id)

        handoff = service.finalize_response_run(
            session,
            ticket,
            run,
            metadata=metadata,
            sections=[_section_result(passed=False)],
        )

        assert ticket.status == NEEDS_HUMAN_REVIEW
        assert run.state == RESPONSE_NEEDS_REVIEW
        assert service.response_state(ticket, run) == "needs_human_review"
        assert handoff["ticket_needs_human_review"] is True
        assert handoff["all_sections_passed"] is False
        assert handoff["departments"][0]["draft_content"] == "Draft section content."
        assert (
            handoff["departments"][0]["evaluation_result"]["overall_pass"] is False
        )


def test_mark_response_failed_preserves_the_intake_handoff(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = service.start_response_run(session, ticket)

        service.mark_response_run_failed(session, run, RuntimeError("LLM down"))

        assert ticket.status == FAILED
        assert run.state == RESPONSE_FAILED
        assert service.response_state(ticket, run) == "failed"
        assert ticket.handoff_payload["schema"] == "rfp_intake.handoff.v1"
        assert "LLM down" in (ticket.error_message or "")


def test_failed_response_can_be_retried_with_the_intake_handoff(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = service.start_response_run(session, ticket)
        service.mark_response_run_failed(session, run, "boom")
        session.refresh(ticket)

        retry = service.start_response_run(session, ticket)

        assert retry.id != run.id
        assert ticket.status == DRAFTING
        assert retry.state == RESPONSE_QUEUED


def test_zero_departments_finalize_as_needs_review(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session, departments=[])
        run = service.start_response_run(session, ticket)
        metadata = storage.get_metadata(session, ticket.id)

        handoff = service.finalize_response_run(
            session, ticket, run, metadata=metadata, sections=[]
        )

        assert ticket.status == NEEDS_HUMAN_REVIEW
        assert handoff["departments"] == []
        assert handoff["ticket_needs_human_review"] is True


def test_prepare_reprocess_refuses_a_ticket_with_an_intake_handoff(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        with pytest.raises(InvalidStatusTransition):
            service.prepare_reprocess(session, ticket)


def test_stale_running_run_is_superseded_by_a_new_trigger(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _complete_ticket(session)
        run = service.start_response_run(session, ticket)
        storage.update_response_run(
            session, run, state=RESPONSE_RUNNING, phase="drafting"
        )

        # The router supersedes a stale run by failing it, then starts a new one.
        service.mark_response_run_failed(session, run, "stale run superseded")
        session.refresh(ticket)
        retry = service.start_response_run(session, ticket)

        assert run.state == RESPONSE_FAILED
        assert retry.state == RESPONSE_QUEUED
