"""Runner tests for Part 3 approval pause, resume, and completion."""

from __future__ import annotations

import uuid

from langgraph.checkpoint.memory import MemorySaver
from sqlmodel import Session

from services.rfp import runner, service, storage
from services.rfp.status import (
    APPROVAL_AWAITING,
    APPROVAL_QUEUED,
    APPROVAL_SUCCEEDED,
    DONE,
    RESPONSE_SUCCEEDED,
    UNDER_EVALUATION,
    WAITING_FOR_APPROVAL,
)

SELECCION_DRAFT = (
    "We will fill the 5 mid-management roles. We commit to a time-to-close of "
    "20 business days. All Nexova engagements include our standard 90-day "
    "satisfaction guarantee. Pricing is quoted in EUR."
)
CAPACITACION_DRAFT = (
    "The leadership program runs for 8 weeks and starts in 6 weeks. All Nexova "
    "engagements include our standard 90-day satisfaction guarantee. Pricing is "
    "quoted in EUR."
)

METADATA = {
    "client_name": "Vantex Retail Group",
    "client_hq": "spain",
    "client_hq_raw": "Madrid",
    "currency": "EUR",
    "services_requested": ["executive search", "training"],
    "departments_needed": ["seleccion", "capacitacion"],
    "language": "en",
    "scope": "Five roles and a leadership programme",
    "volume": {"roles": 5, "participants": 40},
    "missing_fields": [],
    "readability": {"word_count": 200},
}

SECTIONS = [
    {
        "department_id": "seleccion",
        "owner": "Javier Almeida",
        "key_aspects": {"summary": "executive search for 5 roles"},
        "open_questions": [],
        "relevant_extracts": [],
        "draft_content": SELECCION_DRAFT,
        "evaluation_results": {
            "overall_pass": True,
            "review_status": "passed",
            "compliance": {
                "commitments": {"currency": "EUR", "time_to_close_business_days": 20}
            },
        },
        "approval_status": None,
        "approver": None,
        "approved_at": None,
    },
    {
        "department_id": "capacitacion",
        "owner": "Elena Vargas",
        "key_aspects": {"summary": "leadership programme"},
        "open_questions": [],
        "relevant_extracts": [],
        "draft_content": CAPACITACION_DRAFT,
        "evaluation_results": {
            "overall_pass": True,
            "review_status": "passed",
            "compliance": {"commitments": {"currency": "EUR", "training_weeks": 8}},
        },
        "approval_status": None,
        "approver": None,
        "approved_at": None,
    },
]

HANDOFF = {
    "schema": "rfp_response.handoff.v1",
    "ticket_id": "",
    "rfp_id": "NXV-RFP-APPROVAL",
    "status": "under_evaluation",
    "source": {"intake_handoff_schema": "rfp_intake.handoff.v1"},
    "client": {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "currency": "EUR",
    },
    "metadata": METADATA,
    "departments": [
        {
            "department_id": "seleccion",
            "department_name": "Talent Selection Operations",
            "owner": "Javier Almeida",
            "draft_content": SELECCION_DRAFT,
            "open_questions": [],
            "evaluation_result": SECTIONS[0]["evaluation_results"],
            "evaluation_history": [],
            "iterations": 1,
            "max_iterations": 3,
            "review_status": "passed",
            "commitments": {"currency": "EUR", "time_to_close_business_days": 20},
            "reference_sources": [],
            "approval_status": None,
        },
        {
            "department_id": "capacitacion",
            "department_name": "Corporate Training",
            "owner": "Elena Vargas",
            "draft_content": CAPACITACION_DRAFT,
            "open_questions": [],
            "evaluation_result": SECTIONS[1]["evaluation_results"],
            "evaluation_history": [],
            "iterations": 1,
            "max_iterations": 3,
            "review_status": "passed",
            "commitments": {"currency": "EUR", "training_weeks": 8},
            "reference_sources": [],
            "approval_status": None,
        },
    ],
    "ticket_needs_human_review": False,
    "all_sections_passed": True,
    "summary": {"departments": 2, "passed": 2, "needs_human_review": 0},
    "currency": "EUR",
    "generated_at": "2026-12-08T00:00:00+00:00",
}


def _seed(engine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    ticket_id = uuid.uuid4()
    with Session(engine) as session:
        ticket = storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
            source_filename="rfp.pdf",
            raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
        )
        storage.upsert_metadata(session, ticket.id, METADATA)
        storage.replace_sections(session, ticket.id, SECTIONS)
        ticket.status = UNDER_EVALUATION
        session.add(ticket)
        session.commit()
        response_run = storage.create_response_run(
            session,
            ticket_id=ticket.id,
            state=RESPONSE_SUCCEEDED,
        )
        handoff = dict(HANDOFF)
        handoff["ticket_id"] = str(ticket.id)
        storage.update_response_run(
            session, response_run, handoff_payload=handoff
        )
        approval_run = service.start_approval_run(
            session, ticket, response_run=response_run
        )
        return ticket.id, response_run.id, approval_run.id


def _decision(session, run_id, task, actor_name: str):
    run = storage.get_approval_run(session, run_id)
    return service.record_approval_decision(
        session,
        run,
        task,
        action="approve",
        feedback="",
        actor={"name": actor_name, "user_id": "1", "email": f"{actor_name}@nexova.test"},
    )


def test_approval_runner_pauses_then_completes_both_departments(
    rfp_engine, monkeypatch
):
    ticket_id, _response_run_id, approval_run_id = _seed(rfp_engine)
    saver = MemorySaver()
    monkeypatch.setattr(runner, "get_checkpointer", lambda: saver)

    result = runner.run_approval(str(approval_run_id))
    assert result["status"] == "waiting_for_approval"
    assert set(result["pending_departments"]) == {"seleccion", "capacitacion"}

    with Session(rfp_engine) as session:
        run = storage.get_approval_run(session, approval_run_id)
        ticket = storage.get_ticket(session, ticket_id)
        assert run.state == APPROVAL_AWAITING
        assert ticket.status == WAITING_FOR_APPROVAL
        tasks = {
            task.department_id: task
            for task in storage.get_latest_approval_tasks(session, run.id)
        }
        assert set(tasks) == {"seleccion", "capacitacion"}
        capacitacion = tasks["capacitacion"]
        seleccion = tasks["seleccion"]
        assert capacitacion.interrupt_id
        assert seleccion.interrupt_id
        capacitacion_id = capacitacion.id
        seleccion_id = seleccion.id
        _decision(session, approval_run_id, capacitacion, "Elena Vargas")

    result = runner.resume_approval(str(approval_run_id), str(capacitacion_id))
    assert result["status"] == "waiting_for_approval"
    assert result["pending_departments"] == ["seleccion"]

    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        assert ticket.status == WAITING_FOR_APPROVAL
        capacitacion_task = storage.get_approval_task(session, capacitacion_id)
        assert capacitacion_task.status == "approved"
        seleccion_task = storage.get_latest_approval_tasks(
            session, storage.get_approval_run(session, approval_run_id).id
        )
        assert any(task.department_id == "seleccion" for task in seleccion_task)
        seleccion_obj = storage.get_approval_task(session, seleccion_id)
        _decision(session, approval_run_id, seleccion_obj, "Javier Almeida")

    result = runner.resume_approval(str(approval_run_id), str(seleccion_id))
    assert result["status"] == "done"
    assert result["outcome"] == "completed"

    with Session(rfp_engine) as session:
        run = storage.get_approval_run(session, approval_run_id)
        ticket = storage.get_ticket(session, ticket_id)
        document = storage.get_final_document(session, ticket_id)
        assert run.state == APPROVAL_SUCCEEDED
        assert ticket.status == DONE
        assert document is not None
        assert document.currency == "EUR"
        assert "90-day satisfaction guarantee" in document.content_markdown
        assert [section["department_id"] for section in document.sections] == [
            "seleccion",
            "capacitacion",
        ]
        sections = {
            section.department_id: section
            for section in storage.get_sections(session, ticket_id)
        }
        assert sections["seleccion"].approval_status == "approved"
        assert sections["seleccion"].approver == "Javier Almeida"
        assert sections["capacitacion"].approval_status == "approved"


def test_part2_auto_starts_part3_and_enriches_the_handoff(
    rfp_engine, monkeypatch
):
    ticket_id = uuid.uuid4()
    with Session(rfp_engine) as session:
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
            metadata_values={
                "client_name": "Vantex Retail Group",
                "client_hq": "spain",
                "currency": "EUR",
                "departments_needed": ["seleccion"],
                "volume": {"roles": 5},
            },
            sections=[
                {
                    "department_id": "seleccion",
                    "owner": "Javier Almeida",
                    "key_aspects": {"summary": "executive search"},
                    "open_questions": [],
                    "relevant_extracts": ["5 roles"],
                }
            ],
            routing_plan={"departments": [{"department_id": "seleccion"}]},
            synthesis={"summary": "Ask Javier."},
        )
        response_run = service.start_response_run(session, ticket)
        response_run_id = response_run.id

    fake_section = {
        "department_id": "seleccion",
        "department_name": "Talent Selection Operations",
        "owner": "Javier Almeida",
        "draft_content": SELECCION_DRAFT,
        "open_questions": [],
        "evaluation_result": {
            "overall_pass": True,
            "review_status": "passed",
            "compliance": {
                "commitments": {"currency": "EUR", "time_to_close_business_days": 20}
            },
        },
        "evaluation_history": [],
        "iterations": 1,
        "review_status": "passed",
        "commitments": {"currency": "EUR", "time_to_close_business_days": 20},
        "reference_sources": [],
    }
    monkeypatch.setenv("RFP_APPROVAL_AUTO_START", "1")
    monkeypatch.setattr(
        runner,
        "run_response_pipeline",
        lambda handoff, **kwargs: {
            "ticket_id": str(ticket_id),
            "rfp_id": "NXV-RFP-APPROVAL",
            "sections": [fake_section],
            "ticket_needs_human_review": False,
            "all_sections_passed": True,
            "summary": {"departments": 1},
        },
    )
    enqueued: list[str] = []
    monkeypatch.setattr(runner, "enqueue_approval", lambda run_id: enqueued.append(run_id))

    result = runner.run_response(str(response_run_id))
    assert result["approval_state"] == "queued"
    assert enqueued == [result["approval_run_id"]]

    with Session(rfp_engine) as session:
        approval_run = storage.get_approval_run(session, result["approval_run_id"])
        assert approval_run is not None
        department = approval_run.handoff_payload["departments"][0]
        assert department["department_id"] == "seleccion"
        assert department["key_aspects"] == {"summary": "executive search"}
        assert department["section_row_id"]


def test_approval_run_can_be_retried_from_a_failed_enqueue(
    rfp_engine, monkeypatch
):
    ticket_id, response_run_id, approval_run_id = _seed(rfp_engine)
    with Session(rfp_engine) as session:
        run = storage.get_approval_run(session, approval_run_id)
        service.mark_approval_run_failed(session, run, "enqueue failed")

    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        response_run = storage.get_response_run(session, response_run_id)
        retried = service.start_approval_run(
            session, ticket, response_run=response_run
        )
        assert retried.state == APPROVAL_QUEUED
        assert retried.id != approval_run_id
