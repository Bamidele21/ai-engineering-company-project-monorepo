"""HTTP contract tests for Part 2 response generation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

import services.rfp.router as rfp_router
from services.rfp import service, storage
from services.rfp.status import (
    DRAFTING,
    FAILED,
    INTAKE_COMPLETE,
    RESPONSE_FAILED,
    RESPONSE_QUEUED,
    UNDER_EVALUATION,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n%%EOF\n"


def _upload(client, headers, *, filename="rfp.pdf", content=PDF_BYTES):
    return client.post(
        "/rfp/tickets",
        headers=headers,
        files={"file": (filename, content, "application/pdf")},
    )


@pytest.fixture(autouse=True)
def rfp_env(tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    monkeypatch.setattr(rfp_router, "enqueue_intake", lambda ticket_id: None)
    monkeypatch.setattr(rfp_router, "enqueue_response", lambda run_id: None)
    return tmp_path


def _metadata_values():
    return {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "client_hq_raw": "Madrid",
        "currency": "EUR",
        "services_requested": ["executive search"],
        "departments_needed": ["seleccion"],
        "language": "es",
        "scope": "Five roles",
        "deadline": "August 18, 2026",
        "budget_range": None,
        "volume": {"roles": 5},
        "missing_fields": [],
        "readability": {"word_count": 211, "metrics_available": True},
        "word_count": 211,
        "estimated_tokens": 52,
    }


def _section():
    return {
        "department_id": "seleccion",
        "owner": "Javier Almeida",
        "key_aspects": {"summary": "Executive search for 5 roles"},
        "open_questions": ["Seniority?"],
        "relevant_extracts": ["Búsqueda ejecutiva"],
    }


def _complete_ticket(inventory_client, auth_headers, sqlite_engine):
    response = _upload(inventory_client, auth_headers)
    assert response.status_code == 202, response.text
    ticket_id = uuid.UUID(response.json()["ticket_id"])
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        service.mark_intake_complete(
            session,
            ticket,
            metadata_values=_metadata_values(),
            sections=[_section()],
            routing_plan={
                "departments": [{"department_id": "seleccion"}],
                "unrecognized_departments": [],
                "rationale": "Selection requested",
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
    return ticket_id


def _section_result():
    evaluation = {
        "section_id": "t-1:seleccion",
        "department_id": "seleccion",
        "attempt": 1,
        "max_attempts": 3,
        "readability": {"pass": True, "score": 60.0, "details": {}},
        "relevance": {"pass": True, "missing_aspects": []},
        "compliance": {
            "pass": True,
            "rule_ids": ["satisfaction-guarantee-90d"],
            "violations": [],
            "commitments": {"currency": "EUR"},
        },
        "overall_pass": True,
        "feedback_for_generator": "",
        "review_status": "passed",
    }
    return {
        "department_id": "seleccion",
        "department_name": "Talent Selection Operations",
        "owner": "Javier Almeida",
        "draft_content": "Draft content for Vantex.",
        "open_questions": [],
        "evaluation_result": evaluation,
        "evaluation_history": [evaluation],
        "iterations": 1,
        "review_status": "passed",
        "reference_sources": [],
        "commitments": {"currency": "EUR"},
    }


def test_trigger_returns_202_and_creates_a_run(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)

    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )

    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["ticket_id"] == str(ticket_id)
    assert payload["status"] == DRAFTING
    assert payload["run_id"]
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_response_run(session, payload["run_id"])
        assert ticket.status == DRAFTING
        assert run is not None and run.state == RESPONSE_QUEUED


def test_trigger_requires_authentication(inventory_client, auth_headers, sqlite_engine):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)
    response = inventory_client.post(f"/rfp/tickets/{ticket_id}/response")
    assert response.status_code == 401


def test_trigger_unknown_ticket_is_404(inventory_client, auth_headers):
    response = inventory_client.post(
        f"/rfp/tickets/{uuid.uuid4()}/response", headers=auth_headers
    )
    assert response.status_code == 404


def test_trigger_rejects_a_ticket_without_an_intake_handoff(
    inventory_client, auth_headers
):
    upload = _upload(inventory_client, auth_headers)
    ticket_id = upload.json()["ticket_id"]
    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )
    assert response.status_code == 409


def test_duplicate_trigger_conflicts(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)
    first = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )
    second = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )
    assert first.status_code == 202
    assert second.status_code == 409


def test_enqueue_failure_marks_the_run_and_ticket_failed(
    inventory_client, auth_headers, sqlite_engine, monkeypatch
):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)

    def boom(run_id):
        raise RuntimeError("redis down")

    monkeypatch.setattr(rfp_router, "enqueue_response", boom)
    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )

    assert response.status_code == 503
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = storage.get_latest_response_run(session, ticket_id)
        assert ticket.status == FAILED
        assert run.state == RESPONSE_FAILED
        assert ticket.handoff_payload["schema"] == "rfp_intake.handoff.v1"


def test_detail_exposes_response_handoff_and_section_evaluation(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = service.start_response_run(session, ticket)
        metadata = storage.get_metadata(session, ticket_id)
        service.finalize_response_run(
            session, ticket, run, metadata=metadata, sections=[_section_result()]
        )

    response = inventory_client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == UNDER_EVALUATION
    assert payload["response_state"] == "complete"
    assert payload["response_handoff"]["schema"] == "rfp_response.handoff.v1"
    assert payload["response_handoff"]["all_sections_passed"] is True
    assert payload["sections"][0]["draft_content"] == "Draft content for Vantex."
    assert payload["sections"][0]["evaluation_results"]["overall_pass"] is True


def test_detail_response_state_before_trigger(
    inventory_client, auth_headers, sqlite_engine, monkeypatch
):
    monkeypatch.setenv("RFP_RESPONSE_AUTO_START", "0")
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)

    response = inventory_client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["response_state"] == "not_started"


def test_list_accepts_part2_statuses_and_returns_response_state(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)
    inventory_client.post(f"/rfp/tickets/{ticket_id}/response", headers=auth_headers)

    filtered = inventory_client.get(
        f"/rfp/tickets?status={DRAFTING}", headers=auth_headers
    )
    assert filtered.status_code == 200
    payload = filtered.json()
    assert len(payload) == 1
    assert payload[0]["response_state"] == "queued"


def test_stale_active_run_is_superseded(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id = _complete_ticket(inventory_client, auth_headers, sqlite_engine)
    first = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )
    first_run_id = first.json()["run_id"]
    with Session(sqlite_engine) as session:
        run = storage.get_response_run(session, first_run_id)
        run.updated_at = datetime.now(timezone.utc) - timedelta(hours=2)
        session.add(run)
        session.commit()

    second = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/response", headers=auth_headers
    )

    assert second.status_code == 202
    assert second.json()["run_id"] != first_run_id
    with Session(sqlite_engine) as session:
        old = storage.get_response_run(session, first_run_id)
        latest = storage.get_latest_response_run(session, ticket_id)
        assert old.state == RESPONSE_FAILED
        assert latest.id != old.id
        assert latest.state == RESPONSE_QUEUED
