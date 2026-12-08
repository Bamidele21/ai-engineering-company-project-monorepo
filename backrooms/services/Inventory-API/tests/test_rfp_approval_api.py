"""HTTP contract tests for Part 3 approvals and final documents."""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session

import services.rfp.router as rfp_router
from services.rfp import service, storage
from services.rfp.status import (
    APPROVAL_AWAITING,
    APPROVAL_RESUMING,
    DONE,
    WAITING_FOR_APPROVAL,
)
from services.Supply_directory_API.database import get_db, get_users_table

HANDOFF = {
    "schema": "rfp_response.handoff.v1",
    "ticket_id": "",
    "rfp_id": "NXV-RFP-APPROVAL",
    "status": "under_evaluation",
    "client": {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "currency": "EUR",
    },
    "metadata": {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "currency": "EUR",
        "volume": {"roles": 5},
    },
    "departments": [
        {
            "department_id": "seleccion",
            "department_name": "Talent Selection Operations",
            "owner": "Javier Almeida",
            "draft_content": "Draft content for Vantex.",
            "open_questions": [],
            "evaluation_result": {"overall_pass": True},
            "evaluation_history": [],
            "iterations": 1,
            "max_iterations": 3,
            "review_status": "passed",
            "commitments": {"currency": "EUR"},
            "reference_sources": [],
            "approval_status": None,
        }
    ],
    "ticket_needs_human_review": False,
    "all_sections_passed": True,
    "summary": {"departments": 1},
    "currency": "EUR",
    "generated_at": "2026-12-08T00:00:00+00:00",
}


@pytest.fixture(autouse=True)
def rfp_approval_env(monkeypatch):
    approval_calls: list[str] = []
    resume_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        rfp_router, "enqueue_approval", lambda run_id: approval_calls.append(run_id)
    )
    monkeypatch.setattr(
        rfp_router,
        "enqueue_approval_resume",
        lambda run_id, task_id: resume_calls.append((run_id, task_id)),
    )
    return {"approval": approval_calls, "resume": resume_calls}


def _assign_user(user_id: int, *, departments: list[str], arbiter: bool = False):
    with get_db() as db:
        get_users_table(db).update(
            {"department_ids": departments, "is_arbiter": arbiter},
            doc_ids=[user_id],
        )


def _seed_waiting_approval(sqlite_engine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    ticket_id = uuid.uuid4()
    with Session(sqlite_engine) as session:
        ticket = storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
            source_filename="rfp.pdf",
            raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
        )
        storage.upsert_metadata(
            session,
            ticket.id,
            {
                "client_name": "Vantex Retail Group",
                "client_hq": "spain",
                "currency": "EUR",
                "departments_needed": ["seleccion"],
                "volume": {"roles": 5},
            },
        )
        storage.replace_sections(
            session,
            ticket.id,
            [
                {
                    "department_id": "seleccion",
                    "owner": "Javier Almeida",
                    "key_aspects": {"summary": "executive search"},
                    "open_questions": [],
                    "relevant_extracts": [],
                    "draft_content": "Draft content for Vantex.",
                }
            ],
        )
        ticket.status = WAITING_FOR_APPROVAL
        session.add(ticket)
        session.commit()
        response_run = storage.create_response_run(
            session, ticket_id=ticket.id, state="succeeded"
        )
        handoff = dict(HANDOFF)
        handoff["ticket_id"] = str(ticket.id)
        storage.update_response_run(
            session, response_run, handoff_payload=handoff
        )
        approval_run = storage.create_approval_run(
            session,
            ticket_id=ticket.id,
            response_run_id=response_run.id,
            thread_id=f"rfp-{ticket.id}:approval:{uuid.uuid4()}",
            handoff_payload=handoff,
            state=APPROVAL_AWAITING,
        )
        task = storage.upsert_approval_task(
            session,
            run_id=approval_run.id,
            ticket_id=ticket.id,
            department_id="seleccion",
            revision_round=0,
            status="awaiting_approval",
            interrupt_id="interrupt-1",
            owner_name="Javier Almeida",
            approval_payload={"draft_content": "Draft content for Vantex."},
            draft_content="Draft content for Vantex.",
            evaluation_result={"overall_pass": True},
            commitments={"currency": "EUR"},
            arbitration=[],
        )
        return ticket.id, approval_run.id, task.id


def test_start_approval_requires_a_valid_response_handoff(
    inventory_client, auth_headers, sqlite_engine
):
    response = inventory_client.post(
        f"/rfp/tickets/{uuid.uuid4()}/approval", headers=auth_headers
    )
    assert response.status_code == 404


def test_start_approval_creates_and_queues_a_run(
    inventory_client, auth_headers, sqlite_engine, rfp_approval_env
):
    ticket_id, _old_run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    with Session(sqlite_engine) as session:
        storage.reset_approval_results(session, ticket_id)
        ticket = storage.get_ticket(session, ticket_id)
        ticket.status = "under_evaluation"
        session.add(ticket)
        session.commit()

    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approval", headers=auth_headers
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["approval_state"] == "queued"
    assert body["run_id"]
    assert rfp_approval_env["approval"] == [body["run_id"]]

    with Session(sqlite_engine) as session:
        run = storage.get_approval_run(session, body["run_id"])
        assert run.state == "queued"
        assert run.handoff_payload["departments"][0]["key_aspects"]


def test_approval_detail_exposes_tasks_and_permissions(
    inventory_client, auth_headers, sqlite_engine
):
    # The auth app is a separate service; the shared TinyDB fixture user is id 1.
    _assign_user(1, departments=["seleccion"])
    ticket_id, run_id, task_id = _seed_waiting_approval(sqlite_engine)

    response = inventory_client.get(f"/rfp/tickets/{ticket_id}", headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["approval"]["run_id"] == str(run_id)
    assert body["approval"]["state"] == "waiting_for_approval"
    assert body["approval"]["tasks"][0]["department_id"] == "seleccion"
    assert body["approval"]["tasks"][0]["task_id"] == str(task_id)
    assert body["approval"]["tasks"][0]["interrupt_pending"] is True
    assert body["my_approval_departments"] == ["seleccion"]
    assert body["sections"][0]["approval_status"] is None


def test_owner_can_submit_a_decision_and_it_is_queued(
    inventory_client, auth_headers, sqlite_engine, rfp_approval_env
):
    _assign_user(1, departments=["seleccion"])
    ticket_id, run_id, task_id = _seed_waiting_approval(sqlite_engine)

    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "approve"},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["run_id"] == str(run_id)
    assert body["task_id"] == str(task_id)
    assert body["approval_state"] == "resuming"
    assert rfp_approval_env["resume"] == [(str(run_id), str(task_id))]

    with Session(sqlite_engine) as session:
        run = storage.get_approval_run(session, run_id)
        decision = storage.get_approval_decision_for_round(
            session, run.id, "seleccion", 0
        )
        assert run.state == APPROVAL_RESUMING
        assert run.active_resume_decision_id == decision.id
        assert decision.action == "approve"


def test_non_owner_cannot_submit_a_decision(
    inventory_client, auth_headers, sqlite_engine
):
    _assign_user(1, departments=["capacitacion"])
    ticket_id, _run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "approve"},
    )
    assert response.status_code == 403


def test_request_changes_requires_feedback(
    inventory_client, auth_headers, sqlite_engine
):
    _assign_user(1, departments=["seleccion"])
    ticket_id, _run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    response = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "request_changes", "feedback": ""},
    )
    assert response.status_code == 422


def test_duplicate_decision_is_rejected(
    inventory_client, auth_headers, sqlite_engine
):
    _assign_user(1, departments=["seleccion"])
    ticket_id, _run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    first = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "approve"},
    )
    assert first.status_code == 202
    second = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "approve"},
    )
    assert second.status_code == 409


def test_enqueue_failure_rolls_back_the_decision_for_retry(
    inventory_client, auth_headers, sqlite_engine, monkeypatch
):
    _assign_user(1, departments=["seleccion"])
    ticket_id, run_id, task_id = _seed_waiting_approval(sqlite_engine)
    monkeypatch.setattr(
        rfp_router,
        "enqueue_approval_resume",
        lambda run_id, task_id: (_ for _ in ()).throw(RuntimeError("redis down")),
    )
    first = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "approve"},
    )
    assert first.status_code == 503

    with Session(sqlite_engine) as session:
        run = storage.get_approval_run(session, run_id)
        task = storage.get_approval_task(session, task_id)
        assert run.active_resume_decision_id is None
        assert task.status == "awaiting_approval"
        assert storage.get_approval_decision_for_round(
            session, run.id, "seleccion", 0
        ) is None

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        rfp_router,
        "enqueue_approval_resume",
        lambda run_id, task_id: calls.append((run_id, task_id)),
    )
    second = inventory_client.post(
        f"/rfp/tickets/{ticket_id}/approvals/seleccion",
        headers=auth_headers,
        json={"action": "approve"},
    )
    assert second.status_code == 202, second.text
    assert calls == [(str(run_id), str(task_id))]


def test_final_document_endpoint_returns_stored_document(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id, run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        ticket.status = DONE
        session.add(ticket)
        session.commit()
        storage.save_final_document(
            session,
            ticket_id=ticket_id,
            approval_run_id=run_id,
            document={
                "rfp_id": "NXV-RFP-APPROVAL",
                "client_name": "Vantex Retail Group",
                "client_hq": "spain",
                "currency": "EUR",
                "content_markdown": "# Final proposal\n\nApproved.",
                "sections": [{"department_id": "seleccion"}],
                "generated_at": "2026-12-08T00:00:00+00:00",
            },
        )

    response = inventory_client.get(
        f"/rfp/tickets/{ticket_id}/final-document", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["currency"] == "EUR"
    assert "Final proposal" in body["content_markdown"]

    with Session(sqlite_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        assert ticket.status == DONE


def test_final_document_is_404_until_available(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id, _run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    response = inventory_client.get(
        f"/rfp/tickets/{ticket_id}/final-document", headers=auth_headers
    )
    assert response.status_code == 404


def test_list_summary_exposes_approval_state(
    inventory_client, auth_headers, sqlite_engine
):
    ticket_id, _run_id, _task_id = _seed_waiting_approval(sqlite_engine)
    response = inventory_client.get("/rfp/tickets", headers=auth_headers)
    assert response.status_code == 200
    item = next(
        row for row in response.json() if row["ticket_id"] == str(ticket_id)
    )
    assert item["approval_state"] == "waiting_for_approval"
    assert item["status"] == WAITING_FOR_APPROVAL
