"""Storage tests: creation, listing, upserts, and uniqueness."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from services.rfp import storage
from services.rfp.models import RfpDepartmentSection


def _ticket(session: Session, **overrides):
    ticket_id = overrides.pop("ticket_id", uuid.uuid4())
    return storage.create_ticket(
        session,
        ticket_id=ticket_id,
        rfp_id=overrides.pop("rfp_id", f"NXV-RFP-{ticket_id.hex[:8].upper()}"),
        source_filename=overrides.pop("source_filename", "rfp.pdf"),
        raw_pdf_path=overrides.pop(
            "raw_pdf_path", f"data/raw/rfp/{ticket_id}/original.pdf"
        ),
    )


def test_create_fetch_and_list_tickets(rfp_engine):
    with Session(rfp_engine) as session:
        first = _ticket(session)
        second = _ticket(session)
        assert first.status == "analyzing"
        fetched = storage.get_ticket(session, first.id)
        assert fetched is not None and fetched.rfp_id == first.rfp_id
        listed = storage.list_tickets(session)
        assert [ticket.id for ticket in listed] == [second.id, first.id]


def test_list_tickets_filters_by_status(rfp_engine):
    with Session(rfp_engine) as session:
        first = _ticket(session)
        _ticket(session)
        first.status = "failed"
        session.add(first)
        session.commit()
        listed = storage.list_tickets(session, status="failed")
        assert [ticket.id for ticket in listed] == [first.id]


def test_metadata_upsert_is_idempotent(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        storage.upsert_metadata(
            session,
            ticket.id,
            {
                "client_name": "Vantex Retail Group",
                "client_hq": "spain",
                "currency": "EUR",
                "services_requested": ["executive search"],
                "volume": {"roles": 5},
                "readability": {"word_count": 200},
                "word_count": 200,
                "estimated_tokens": 50,
            },
        )
        storage.upsert_metadata(
            session, ticket.id, {"scope": "Five roles and a leadership program"}
        )
        metadata = storage.get_metadata(session, ticket.id)
        assert metadata is not None
        assert metadata.client_name == "Vantex Retail Group"
        assert metadata.scope == "Five roles and a leadership program"
        assert metadata.readability == {"word_count": 200}


def test_replace_sections_is_idempotent(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        first = [
            {
                "department_id": "seleccion",
                "owner": "Javier Almeida",
                "key_aspects": {"summary": "old"},
                "open_questions": [],
            }
        ]
        storage.replace_sections(session, ticket.id, first)
        second = [
            {
                "department_id": "seleccion",
                "owner": "Javier Almeida",
                "key_aspects": {"summary": "new"},
                "open_questions": ["How many roles?"],
                "relevant_extracts": ["Five roles"],
            },
            {
                "department_id": "capacitacion",
                "owner": "Elena Vargas",
                "key_aspects": {"summary": "training"},
                "open_questions": [],
            },
        ]
        storage.replace_sections(session, ticket.id, second)
        sections = storage.get_sections(session, ticket.id)
        assert {section.department_id for section in sections} == {
            "seleccion",
            "capacitacion",
        }
        seleccion = next(s for s in sections if s.department_id == "seleccion")
        assert seleccion.key_aspects == {"summary": "new"}
        assert seleccion.open_questions == ["How many roles?"]


def test_duplicate_department_per_ticket_is_rejected(rfp_engine):
    with Session(rfp_engine) as session:
        ticket = _ticket(session)
        session.add(
            RfpDepartmentSection(
                ticket_id=ticket.id,
                department_id="soporte",
                owner_name="Roberto Díaz",
            )
        )
        session.commit()
        session.add(
            RfpDepartmentSection(
                ticket_id=ticket.id,
                department_id="soporte",
                owner_name="Roberto Díaz",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_ensure_schema_is_idempotent(rfp_engine):
    storage.ensure_rfp_schema(rfp_engine)
    storage.ensure_rfp_schema(rfp_engine)
