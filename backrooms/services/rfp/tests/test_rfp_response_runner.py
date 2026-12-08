"""Runner tests for Part 2 execution, progress persistence, and auto-start."""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session

from services.rfp import runner, service, storage
from services.rfp.status import (
    DRAFTING,
    FAILED,
    INTAKE_COMPLETE,
    NEEDS_HUMAN_REVIEW,
    RESPONSE_FAILED,
    RESPONSE_SUCCEEDED,
    UNDER_EVALUATION,
)

INTAKE_RESULT = {
    "is_rfp": True,
    "classification": {
        "is_rfp": True,
        "confidence": 0.97,
        "reason": "Formal RFP",
        "document_type": "formal_rfp",
        "detected_services": ["seleccion"],
        "language": "es",
    },
    "metadata": {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "client_hq_raw": "Madrid",
        "currency": "EUR",
        "services_requested": ["executive search"],
        "departments_needed": ["seleccion"],
        "language": "es",
        "scope": "Five mid-management roles",
        "deadline": "August 18, 2026",
        "budget_range": None,
        "volume": {"roles": 5},
        "missing_fields": [],
    },
    "routing_plan": {
        "departments": [{"department_id": "seleccion", "extracts": ["..."]}],
        "unrecognized_departments": [],
        "rationale": "Selection is explicitly requested",
    },
    "sections": [
        {
            "department_id": "seleccion",
            "owner": "Javier Almeida",
            "key_aspects": {"summary": "Executive search for 5 roles"},
            "open_questions": ["What seniority mix?"],
            "relevant_extracts": ["Búsqueda ejecutiva para 5 posiciones"],
        }
    ],
    "synthesis": {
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
    "readability": {"word_count": 200, "estimated_tokens": 50},
}


def _section_result(*, passed: bool = True):
    evaluation = {
        "section_id": "t-1:seleccion",
        "department_id": "seleccion",
        "attempt": 1,
        "max_attempts": 3,
        "readability": {"pass": passed, "score": 60.0, "details": {}},
        "relevance": {"pass": passed, "missing_aspects": []},
        "compliance": {
            "pass": passed,
            "rule_ids": ["satisfaction-guarantee-90d"],
            "violations": [],
            "commitments": {"currency": "EUR"},
        },
        "overall_pass": passed,
        "feedback_for_generator": "",
        "review_status": "passed" if passed else "needs_human_review",
    }
    return {
        "department_id": "seleccion",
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


def _response_result(*, passed: bool = True):
    return {
        "ticket_id": "t-1",
        "rfp_id": "NXV-RFP-TEST",
        "sections": [_section_result(passed=passed)],
        "ticket_needs_human_review": not passed,
        "all_sections_passed": passed,
        "summary": {"departments": 1},
    }


def _seed_complete_ticket(engine):
    ticket_id = uuid.uuid4()
    with Session(engine) as session:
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
            metadata_values=INTAKE_RESULT["metadata"],
            sections=INTAKE_RESULT["sections"],
            routing_plan=INTAKE_RESULT["routing_plan"],
            synthesis=INTAKE_RESULT["synthesis"],
        )
        run = service.start_response_run(session, ticket)
        return ticket_id, run.id


def _seed_analyzing_ticket(engine, tmp_path):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    ticket_id = uuid.uuid4()
    with Session(engine) as session:
        storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
            source_filename="rfp.pdf",
            raw_pdf_path=str(pdf),
        )
    return ticket_id


def test_run_response_persists_drafts_evaluations_and_handoff(
    rfp_engine, monkeypatch
):
    ticket_id, run_id = _seed_complete_ticket(rfp_engine)
    events: list[str] = []

    def fake_pipeline(handoff, *, progress=None, **kwargs):
        def emit(event):
            events.append(event["type"])
            progress(event)

        emit(
            {
                "type": "response_started",
                "ticket_id": str(ticket_id),
                "department_ids": ["seleccion"],
            }
        )
        emit(
            {
                "type": "section_drafted",
                "ticket_id": str(ticket_id),
                "department_id": "seleccion",
                "attempt": 1,
                "content_markdown": "Progress draft",
                "open_questions": [],
            }
        )
        emit(
            {
                "type": "evaluation_started",
                "ticket_id": str(ticket_id),
                "department_id": "seleccion",
                "attempt": 1,
            }
        )
        emit(
            {
                "type": "section_evaluated",
                "ticket_id": str(ticket_id),
                "department_id": "seleccion",
                "attempt": 1,
                "evaluation_result": _section_result()["evaluation_result"],
                "review_status": "passed",
                "open_questions": [],
                "reference_sources": [],
            }
        )
        return _response_result(passed=True)

    monkeypatch.setattr(runner, "run_response_pipeline", fake_pipeline)

    result = runner.run_response(str(run_id))

    assert result["status"] == UNDER_EVALUATION
    assert result["response_state"] == "complete"
    assert "section_drafted" in events
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_response_run(session, run_id)
        section = storage.get_sections(session, ticket_id)[0]
        assert ticket.status == UNDER_EVALUATION
        assert run.state == RESPONSE_SUCCEEDED
        assert run.handoff_payload["schema"] == "rfp_response.handoff.v1"
        assert section.draft_content == "Draft section content."
        assert section.evaluation_results["overall_pass"] is True


def test_run_response_marks_failed_and_preserves_intake_handoff(
    rfp_engine, monkeypatch
):
    ticket_id, run_id = _seed_complete_ticket(rfp_engine)

    def boom(handoff, *, progress=None, **kwargs):
        raise RuntimeError("LLM outage")

    monkeypatch.setattr(runner, "run_response_pipeline", boom)

    with pytest.raises(RuntimeError):
        runner.run_response(str(run_id))

    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_response_run(session, run_id)
        assert ticket.status == FAILED
        assert run.state == RESPONSE_FAILED
        assert ticket.handoff_payload["schema"] == "rfp_intake.handoff.v1"
        assert "LLM outage" in (run.error_message or "")


def test_run_response_skips_terminal_reruns(rfp_engine, monkeypatch):
    ticket_id, run_id = _seed_complete_ticket(rfp_engine)
    monkeypatch.setattr(
        runner, "run_response_pipeline", lambda *args, **kwargs: _response_result()
    )
    runner.run_response(str(run_id))

    result = runner.run_response(str(run_id))

    assert result["skipped"] is True
    assert result["status"] == RESPONSE_SUCCEEDED


def test_run_response_does_not_convert_the_pdf(rfp_engine, monkeypatch):
    _ticket_id, run_id = _seed_complete_ticket(rfp_engine)
    monkeypatch.setattr(
        runner, "run_response_pipeline", lambda *args, **kwargs: _response_result()
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("run_response must not re-read the PDF")

    monkeypatch.setattr(runner, "convert_pdf_to_markdown", forbidden)

    runner.run_response(str(run_id))


def test_run_response_needs_review_result(rfp_engine, monkeypatch):
    ticket_id, run_id = _seed_complete_ticket(rfp_engine)
    monkeypatch.setattr(
        runner,
        "run_response_pipeline",
        lambda *args, **kwargs: _response_result(passed=False),
    )

    result = runner.run_response(str(run_id))

    assert result["status"] == NEEDS_HUMAN_REVIEW
    assert result["response_state"] == "needs_human_review"


def test_intake_auto_starts_response(rfp_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setenv("RFP_RESPONSE_AUTO_START", "1")
    monkeypatch.setattr(
        runner,
        "convert_pdf_to_markdown",
        lambda path: "# RFP\n\nVantex needs five roles.",
    )
    monkeypatch.setattr(runner, "run_pipeline", lambda *args, **kwargs: INTAKE_RESULT)
    enqueued: list[str] = []
    monkeypatch.setattr(runner, "enqueue_response", enqueued.append)
    ticket_id = _seed_analyzing_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "drafting"
    assert result["response_state"] == "queued"
    assert result["response_run_id"] is not None
    assert enqueued == [result["response_run_id"]]
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_latest_response_run(session, ticket_id)
        assert ticket.status == DRAFTING
        assert run.state == "queued"
        assert ticket.handoff_payload["schema"] == "rfp_intake.handoff.v1"


def test_intake_auto_start_enqueue_failure_marks_failed_but_keeps_handoff(
    rfp_engine, tmp_path, monkeypatch
):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setenv("RFP_RESPONSE_AUTO_START", "1")
    monkeypatch.setattr(
        runner,
        "convert_pdf_to_markdown",
        lambda path: "# RFP\n\nVantex needs five roles.",
    )
    monkeypatch.setattr(runner, "run_pipeline", lambda *args, **kwargs: INTAKE_RESULT)

    def boom(run_id):
        raise RuntimeError("redis down")

    monkeypatch.setattr(runner, "enqueue_response", boom)
    ticket_id = _seed_analyzing_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "failed"
    assert result["response_state"] == "failed"
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_latest_response_run(session, ticket_id)
        assert ticket.status == FAILED
        assert ticket.handoff_payload["schema"] == "rfp_intake.handoff.v1"
        assert run.state == RESPONSE_FAILED


def test_intake_auto_start_can_be_disabled(rfp_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setenv("RFP_RESPONSE_AUTO_START", "0")
    monkeypatch.setattr(
        runner,
        "convert_pdf_to_markdown",
        lambda path: "# RFP\n\nVantex needs five roles.",
    )
    monkeypatch.setattr(runner, "run_pipeline", lambda *args, **kwargs: INTAKE_RESULT)
    enqueued: list[str] = []
    monkeypatch.setattr(runner, "enqueue_response", enqueued.append)
    ticket_id = _seed_analyzing_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "intake_complete"
    assert result["response_run_id"] is None
    assert enqueued == []
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        assert ticket.status == INTAKE_COMPLETE
