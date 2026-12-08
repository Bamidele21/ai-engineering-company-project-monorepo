"""Status-transition and handoff tests for the RFP service layer."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlmodel import Session

from services.rfp import service, storage
from services.rfp.status import (
    ANALYZING,
    DISCARDED,
    FAILED,
    INTAKE_COMPLETE,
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
        "missing_fields": ["budget_range"],
        "readability": {"word_count": 200, "metrics_available": True},
        "word_count": 200,
        "estimated_tokens": 50,
        "raw_extraction": {"client_name": "Vantex Retail Group"},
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


def _routing_plan():
    return {
        "departments": [{"department_id": "seleccion", "extracts": ["..."]}],
        "unrecognized_departments": [],
        "rationale": "Selection is explicitly requested",
    }


def _synthesis():
    return {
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
    }


def test_mark_intake_complete_persists_handoff(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        handoff = service.mark_intake_complete(
            session,
            ticket,
            metadata_values=_metadata_values(),
            sections=[_section()],
            routing_plan=_routing_plan(),
            synthesis=_synthesis(),
        )
        assert ticket.status == INTAKE_COMPLETE
        assert handoff["schema"] == service.HANDOFF_SCHEMA
        assert handoff["ticket_id"] == str(ticket.id)
        assert handoff["departments"][0]["owner"] == "Javier Almeida"
        assert handoff["metadata"]["currency"] == "EUR"
        json.dumps(handoff)  # must be JSON serializable
        assert storage.get_metadata(session, ticket.id).client_name == "Vantex Retail Group"
        assert len(storage.get_sections(session, ticket.id)) == 1


def test_invalid_transition_is_rejected(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        service.transition_ticket(session, ticket, INTAKE_COMPLETE)
        with pytest.raises(InvalidStatusTransition):
            service.transition_ticket(session, ticket, FAILED)


def test_mark_discarded_persists_classification(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        service.mark_discarded(
            session,
            ticket,
            {
                "is_rfp": False,
                "reason": "HireStream is selling an ATS to Nexova",
                "document_type": "vendor_pitch",
            },
        )
        assert ticket.status == DISCARDED
        assert ticket.classification["document_type"] == "vendor_pitch"


def test_mark_failed_records_a_sanitized_message(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        service.mark_failed(session, ticket.id, RuntimeError("conversion exploded"))
        refreshed = storage.get_ticket(session, ticket.id)
        assert refreshed.status == FAILED
        assert "RuntimeError: conversion exploded" in refreshed.error_message


def test_mark_failed_never_downgrades_a_complete_ticket(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        service.mark_intake_complete(
            session,
            ticket,
            metadata_values=_metadata_values(),
            sections=[_section()],
            routing_plan=_routing_plan(),
            synthesis=_synthesis(),
        )
        service.mark_failed(session, ticket.id, RuntimeError("late failure"))
        refreshed = storage.get_ticket(session, ticket.id)
        assert refreshed.status == INTAKE_COMPLETE
        assert refreshed.error_message is None


def test_prepare_reprocess_resets_failed_results(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        storage.upsert_metadata(session, ticket.id, {"client_name": "Vantex"})
        storage.replace_sections(session, ticket.id, [_section()])
        service.mark_failed(session, ticket.id, RuntimeError("boom"))
        service.prepare_reprocess(session, ticket)
        assert ticket.status == ANALYZING
        assert ticket.error_message is None
        assert storage.get_metadata(session, ticket.id) is None
        assert storage.get_sections(session, ticket.id) == []


def test_prepare_reprocess_rejects_complete_ticket(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        service.mark_intake_complete(
            session,
            ticket,
            metadata_values=_metadata_values(),
            sections=[_section()],
            routing_plan=_routing_plan(),
            synthesis=_synthesis(),
        )
        with pytest.raises(InvalidStatusTransition):
            service.prepare_reprocess(session, ticket)
