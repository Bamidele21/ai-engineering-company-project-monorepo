"""Service-level tests for Part 3 approval run rules."""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session

from services.rfp import service, storage
from services.rfp.status import (
    APPROVAL_AWAITING,
    APPROVAL_RESUMING,
    DONE,
    NEEDS_HUMAN_REVIEW,
    RESPONSE_SUCCEEDED,
    UNDER_EVALUATION,
    WAITING_FOR_APPROVAL,
    InvalidStatusTransition,
)


def _seed(engine, *, departments: list[str] | None = None):
    ticket_id = uuid.uuid4()
    departments = departments if departments is not None else ["seleccion"]
    with Session(engine) as session:
        ticket = storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
            source_filename="rfp.pdf",
            raw_pdf_path=f"data/raw/rfp/{ticket_id}/original.pdf",
        )
        ticket.status = UNDER_EVALUATION
        session.add(ticket)
        session.commit()
        sections = [
            {
                "department_id": department_id,
                "owner": department_id,
                "key_aspects": {"summary": department_id},
                "open_questions": [],
                "relevant_extracts": [],
                "draft_content": "Draft",
            }
            for department_id in departments
        ]
        if sections:
            storage.replace_sections(session, ticket.id, sections)
        response_run = storage.create_response_run(
            session, ticket_id=ticket.id, state=RESPONSE_SUCCEEDED
        )
        storage.update_response_run(
            session,
            response_run,
            handoff_payload={
                "schema": "rfp_response.handoff.v1",
                "ticket_id": str(ticket.id),
                "rfp_id": "NXV-RFP",
                "metadata": {"client_hq": "spain", "currency": "EUR"},
                "departments": [
                    {
                        "department_id": department_id,
                        "owner": department_id,
                        "draft_content": "Draft",
                        "evaluation_result": {"overall_pass": True},
                        "commitments": {"currency": "EUR"},
                    }
                    for department_id in departments
                ],
            },
        )
        return ticket.id, response_run.id


def test_start_approval_run_enriches_the_handoff(rfp_engine):
    ticket_id, response_run_id = _seed(rfp_engine)
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        response_run = storage.get_response_run(session, response_run_id)
        run = service.start_approval_run(
            session, ticket, response_run=response_run
        )
        assert run.state == "queued"
        assert run.thread_id.startswith(f"rfp-{ticket_id}:approval:")
        assert run.handoff_payload["departments"][0]["key_aspects"] == {
            "summary": "seleccion"
        }
        with pytest.raises(service.ApprovalRunInProgress):
            service.start_approval_run(session, ticket, response_run=response_run)


def test_start_approval_rejects_an_empty_department_handoff(rfp_engine):
    ticket_id, response_run_id = _seed(rfp_engine, departments=[])
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        response_run = storage.get_response_run(session, response_run_id)
        with pytest.raises(InvalidStatusTransition):
            service.start_approval_run(
                session, ticket, response_run=response_run
            )


def test_decision_busy_and_duplicate_rules(rfp_engine):
    ticket_id, _response_run_id = _seed(rfp_engine)
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = service.start_approval_run(session, ticket)
        task = storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            status="awaiting_approval",
            interrupt_id="int-1",
        )
        run.state = APPROVAL_AWAITING
        session.add(run)
        session.commit()
        actor = {"name": "Javier Almeida", "user_id": "1", "email": "j@nexova.test"}
        first = service.record_approval_decision(
            session,
            run,
            task,
            action="approve",
            feedback="",
            actor=actor,
            interrupt_id="int-1",
        )
        assert first.action == "approve"
        assert run.state == APPROVAL_RESUMING
        task.status = "awaiting_approval"
        session.add(task)
        session.commit()
        with pytest.raises(service.ApprovalRunBusy):
            service.record_approval_decision(
                session,
                run,
                task,
                action="approve",
                feedback="",
                actor=actor,
            )
        run.active_resume_decision_id = None
        run.state = APPROVAL_AWAITING
        session.add(run)
        session.commit()
        with pytest.raises(service.ApprovalDecisionConflict):
            service.record_approval_decision(
                session,
                run,
                task,
                action="approve",
                feedback="",
                actor=actor,
            )


def test_finalize_approval_run_sets_done_or_needs_review(rfp_engine):
    ticket_id, _response_run_id = _seed(rfp_engine)
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = service.start_approval_run(session, ticket)
        ticket.status = WAITING_FOR_APPROVAL
        session.add(ticket)
        session.commit()
        task = storage.upsert_approval_task(
            session,
            run_id=run.id,
            ticket_id=ticket_id,
            department_id="seleccion",
            revision_round=0,
            status="approved",
            decision={"approver": "Javier Almeida"},
        )
        service.finalize_approval_run(
            session,
            ticket,
            run,
            document={
                "rfp_id": "NXV-RFP",
                "client_name": "Vantex",
                "client_hq": "spain",
                "currency": "EUR",
                "content_markdown": "# Proposal",
                "sections": [],
                "generated_at": "2026-12-08T00:00:00+00:00",
            },
            approved_tasks=[task],
            needs_review=False,
        )
        assert ticket.status == DONE
        assert storage.get_final_document(session, ticket_id) is not None

    ticket_id, _response_run_id = _seed(rfp_engine)
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        run = service.start_approval_run(session, ticket)
        ticket.status = WAITING_FOR_APPROVAL
        session.add(ticket)
        session.commit()
        service.finalize_approval_run(
            session,
            ticket,
            run,
            document=None,
            approved_tasks=[],
            needs_review=True,
            error_message="unresolved arbitration",
        )
        assert ticket.status == NEEDS_HUMAN_REVIEW
        assert storage.get_final_document(session, ticket_id) is None
