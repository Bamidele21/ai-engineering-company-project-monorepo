"""HTTP contract tests for RFP intake (auth, validation, polling payloads)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

import services.rfp.router as rfp_router
from services.rfp import service, storage

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n%%EOF\n"


def _upload(
    client,
    headers,
    *,
    filename="rfp.pdf",
    content=PDF_BYTES,
    content_type="application/pdf",
):
    return client.post(
        "/rfp/tickets",
        headers=headers,
        files={"file": (filename, content, content_type)},
    )


@pytest.fixture(autouse=True)
def rfp_env(tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    monkeypatch.setattr(rfp_router, "enqueue_intake", lambda ticket_id: None)
    return tmp_path


def _metadata_values():
    return {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "client_hq_raw": "Madrid",
        "currency": "EUR",
        "services_requested": ["executive search", "corporate training"],
        "departments_needed": ["seleccion", "capacitacion"],
        "language": "es",
        "scope": "Five roles and a leadership program",
        "deadline": "August 18, 2026",
        "budget_range": None,
        "volume": {"roles": 5, "training_participants": 40},
        "missing_fields": ["budget_range"],
        "readability": {"word_count": 211, "metrics_available": True},
        "word_count": 211,
        "estimated_tokens": 52,
        "raw_extraction": {"client_name": "Vantex Retail Group"},
    }


def _section(department_id: str, owner: str):
    return {
        "department_id": department_id,
        "owner": owner,
        "key_aspects": {"summary": f"{department_id} summary"},
        "open_questions": [f"{department_id} question"],
        "relevant_extracts": [f"{department_id} extract"],
    }


def _complete_ticket(inventory_client, auth_headers, sqlite_engine, tmp_path):
    response = _upload(inventory_client, auth_headers)
    assert response.status_code == 202, response.text
    ticket_id = uuid.UUID(response.json()["ticket_id"])
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        service.mark_intake_complete(
            session,
            ticket,
            metadata_values=_metadata_values(),
            sections=[
                _section("seleccion", "Javier Almeida"),
                _section("capacitacion", "Elena Vargas"),
            ],
            routing_plan={
                "departments": [
                    {"department_id": "seleccion"},
                    {"department_id": "capacitacion"},
                ],
                "unrecognized_departments": [],
                "rationale": "Both services requested",
            },
            synthesis={
                "summary": "Ask Javier and Elena for their inputs.",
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


def test_upload_creates_analyzing_ticket_and_stores_pdf(
    inventory_client, auth_headers, sqlite_engine, rfp_env
):
    response = _upload(inventory_client, auth_headers)

    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["status"] == "analyzing"
    assert payload["rfp_id"].startswith("NXV-RFP-")

    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, uuid.UUID(payload["ticket_id"]))
        assert ticket.status == "analyzing"
        assert ticket.source_filename == "rfp.pdf"
        assert ticket.celery_task_id == payload["ticket_id"]
        stored = ticket.raw_pdf_path
        from pathlib import Path

        path = Path(stored)
        assert path.is_absolute()
        assert path.is_file()
        assert path.read_bytes() == PDF_BYTES


def test_upload_requires_authentication(inventory_client):
    response = _upload(inventory_client, None)
    assert response.status_code == 401


def test_upload_rejects_non_pdf_filename(inventory_client, auth_headers):
    response = _upload(inventory_client, auth_headers, filename="rfp.txt")
    assert response.status_code == 400


def test_upload_rejects_empty_and_non_pdf_content(inventory_client, auth_headers):
    empty = _upload(inventory_client, auth_headers, content=b"")
    assert empty.status_code == 400
    fake = _upload(inventory_client, auth_headers, content=b"not a pdf")
    assert fake.status_code == 400


def test_upload_rejects_oversized_pdf(inventory_client, auth_headers, monkeypatch):
    monkeypatch.setenv("RFP_MAX_UPLOAD_BYTES", "10")
    response = _upload(inventory_client, auth_headers, content=PDF_BYTES + b"x" * 50)
    assert response.status_code == 413


def test_enqueue_failure_marks_ticket_failed(
    inventory_client, auth_headers, sqlite_engine, monkeypatch
):
    def boom(ticket_id):
        raise RuntimeError("redis down")

    monkeypatch.setattr(rfp_router, "enqueue_intake", boom)
    response = _upload(inventory_client, auth_headers)
    assert response.status_code == 503
    with Session(sqlite_engine) as session:
        tickets = storage.list_tickets(session)
        assert len(tickets) == 1
        assert tickets[0].status == "failed"
        assert "redis down" in tickets[0].error_message


def test_detail_returns_metadata_owners_and_handoff(
    inventory_client, auth_headers, sqlite_engine, tmp_path
):
    ticket_id = _complete_ticket(
        inventory_client, auth_headers, sqlite_engine, tmp_path
    )
    response = inventory_client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "intake_complete"
    assert payload["metadata"]["client_hq"] == "spain"
    assert payload["metadata"]["currency"] == "EUR"
    assert [section["department_id"] for section in payload["sections"]] == [
        "seleccion",
        "capacitacion",
    ]
    assert payload["sections"][0]["department_name"] == "Talent Selection Operations"
    assert payload["sections"][0]["owner"] == "Javier Almeida"
    assert payload["sections"][1]["owner"] == "Elena Vargas"
    assert payload["synthesis"]["summary"]
    assert payload["handoff_payload"]["schema"] == "rfp_intake.handoff.v1"
    assert payload["handoff_payload"]["ticket_id"] == str(ticket_id)


def test_list_and_status_filter(inventory_client, auth_headers, sqlite_engine, tmp_path):
    ticket_id = _complete_ticket(
        inventory_client, auth_headers, sqlite_engine, tmp_path
    )
    listed = inventory_client.get("/rfp/tickets", headers=auth_headers)
    assert listed.status_code == 200
    assert [item["ticket_id"] for item in listed.json()] == [str(ticket_id)]
    assert listed.json()[0]["client_name"] == "Vantex Retail Group"

    filtered = inventory_client.get(
        "/rfp/tickets?status=intake_complete", headers=auth_headers
    )
    assert len(filtered.json()) == 1
    invalid = inventory_client.get("/rfp/tickets?status=bogus", headers=auth_headers)
    assert invalid.status_code == 400


def test_analyzing_ticket_is_reported_stale(
    inventory_client, auth_headers, sqlite_engine
):
    response = _upload(inventory_client, auth_headers)
    ticket_id = uuid.UUID(response.json()["ticket_id"])
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        ticket.updated_at = datetime.now(timezone.utc) - timedelta(hours=2)
        session.add(ticket)
        session.commit()

    detail = inventory_client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["is_stale"] is True


def test_unknown_ticket_returns_404(inventory_client, auth_headers):
    response = inventory_client.get(f"/rfp/tickets/{uuid.uuid4()}", headers=auth_headers)
    assert response.status_code == 404
