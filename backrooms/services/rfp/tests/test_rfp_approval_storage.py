"""Storage tests for Part 3 approval runs, tasks, decisions, and documents."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from services.rfp import storage
from services.rfp.status import APPROVAL_AWAITING, WAITING_FOR_APPROVAL


def _ticket(engine, *, status: str = WAITING_FOR_APPROVAL):
    ticket_id = uuid.uuid4()
    with Session(engine) as session:
        ticket = storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
            source_filename="rfp.pdf",
            raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
        )
        ticket.status = status
        session.add(ticket)
        session.commit()
        storage.replace_sections(
            session,
            ticket.id,
            [
                {
                    "department_id": "seleccion",
                    "owner": "Javier Almeida",
                    "key_aspects": {"summary": "execution"},
                    "open_questions": [],
                    "relevant_extracts": [],
                    "draft_content": "Draft",
                }
            ],
        )
        return ticket.id


def _run(session, ticket_id):
    return storage.create_approval_run(
        session,
        ticket_id=ticket_id,
        response_run_id=None,
        thread_id=f"rfp-{ticket_id}:approval:{uuid.uuid4()}",
        handoff_payload={"schema": "rfp_response.handoff.v1"},
        state=APPROVAL_AWAITING,
    )


def test_approval_run_task_decision_and_document_round_trip(rfp_engine):
    ticket_id = _ticket(rfp_engine)
    with Session(rfp_engine) as session:
        run = _run(session, ticket_id)
        task = storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            revision_round=0,
            status="awaiting_approval",
            interrupt_id="int-1",
            draft_content="Draft",
            evaluation_result={"overall_pass": True},
            commitments={"currency": "EUR"},
            arbitration=[{"trigger_id": "currency-mismatch"}],
        )
        decision = storage.create_approval_decision(
            session,
            run_id=run.id,
            task_id=task.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            revision_round=0,
            action="approve",
            feedback="",
            approver_user_id="1",
            approver_name="Javier Almeida",
            approver_email="javier@nexova.test",
            trigger_ids=[],
            interrupt_id="int-1",
        )
        document = storage.save_final_document(
            session,
            ticket_id=ticket_id,
            approval_run_id=run.id,
            document={
                "rfp_id": "NXV-RFP",
                "client_name": "Vantex",
                "client_hq": "spain",
                "currency": "EUR",
                "content_markdown": "# Proposal",
                "sections": [{"department_id": "seleccion"}],
                "generated_at": "2026-12-08T00:00:00+00:00",
            },
        )

        assert storage.get_approval_run(session, run.id).id == run.id
        assert storage.get_latest_approval_run(session, ticket_id).id == run.id
        assert storage.get_approval_task(session, task.id).interrupt_id == "int-1"
        assert (
            storage.get_approval_decision_for_round(
                session, run.id, "seleccion", 0
            ).id
            == decision.id
        )
        assert storage.get_final_document(session, ticket_id).id == document.id
        assert storage.get_final_document_by_run(session, run.id).id == document.id

        again = storage.save_final_document(
            session,
            ticket_id=ticket_id,
            approval_run_id=run.id,
            document={"content_markdown": "different"},
        )
        assert again.id == document.id


def test_task_and_decision_rounds_are_unique(rfp_engine):
    ticket_id = _ticket(rfp_engine)
    with Session(rfp_engine) as session:
        run = _run(session, ticket_id)
        first = storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            revision_round=0,
            status="awaiting_approval",
        )
        again = storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            revision_round=0,
            status="approved",
        )
        assert again.id == first.id
        assert again.status == "approved"

        session.add(
            storage.RfpApprovalTask(
                run_id=run.id,
                ticket_id=ticket_id,
                department_id="seleccion",
                revision_round=0,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_reset_approval_results_clears_runs_and_section_signoff(rfp_engine):
    ticket_id = _ticket(rfp_engine)
    with Session(rfp_engine) as session:
        run = _run(session, ticket_id)
        storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            revision_round=0,
            status="approved",
        )
        storage.update_section_approval(
            session,
            ticket_id,
            "seleccion",
            status="approved",
            approver="Javier Almeida",
        )
        session.commit()
        storage.reset_approval_results(session, ticket_id)
        assert storage.get_latest_approval_run(session, ticket_id) is None
        section = storage.get_section(session, ticket_id, "seleccion")
        assert section.approval_status is None
        assert section.approver is None
