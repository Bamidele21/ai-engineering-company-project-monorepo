"""Runner tests: persistence, discard, failure truthfulness, redelivery skip."""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session

from services.rfp import runner, service, storage
from services.rfp.status import DISCARDED, FAILED, INTAKE_COMPLETE

CANNED_RESULT = {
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
        "missing_fields": ["budget_range"],
        "raw_extraction": {"client_name": "Vantex Retail Group"},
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
            "key_aspects": {
                "summary": "Executive search for 5 roles",
                "what_nexova_needs": ["Role profiles"],
                "volume_figures": {"roles": 5},
            },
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
    "readability": {
        "word_count": 200,
        "estimated_tokens": 50,
        "metrics_available": True,
    },
}

DISCARD_RESULT = {
    "is_rfp": False,
    "classification": {
        "is_rfp": False,
        "confidence": 0.99,
        "reason": "Vendor pitch",
        "document_type": "vendor_pitch",
        "detected_services": [],
        "language": "en",
    },
    "metadata": None,
    "routing_plan": None,
    "sections": [],
    "synthesis": None,
    "readability": {"word_count": 60, "estimated_tokens": 15},
}


def _seed_ticket(engine, tmp_path):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    ticket_id = uuid.uuid4()
    with Session(engine) as session:
        storage.create_ticket(
            session,
            ticket_id=ticket_id,
            rfp_id=f"NXV-RFP-{ticket_id.hex[:8].upper()}",
            source_filename="source.pdf",
            raw_pdf_path=str(pdf),
        )
    return ticket_id


def test_runner_persists_complete_result(rfp_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setattr(
        runner,
        "convert_pdf_to_markdown",
        lambda path: "# RFP\n\nVantex Retail Group needs five roles.",
    )
    monkeypatch.setattr(runner, "run_pipeline", lambda markdown, **kwargs: CANNED_RESULT)
    ticket_id = _seed_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "intake_complete"
    assert result["departments"] == ["seleccion"]
    assert (tmp_path / "rfp" / str(ticket_id) / "document.md").is_file()
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        assert ticket.status == INTAKE_COMPLETE
        assert ticket.markdown_path
        metadata = storage.get_metadata(session, ticket_id)
        assert metadata.client_name == "Vantex Retail Group"
        assert metadata.word_count == 200
        assert ticket.classification["document_type"] == "formal_rfp"
        sections = storage.get_sections(session, ticket_id)
        assert [section.department_id for section in sections] == ["seleccion"]
        assert ticket.handoff_payload["departments"][0]["owner"] == "Javier Almeida"


def test_runner_discards_a_non_rfp(rfp_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setattr(runner, "convert_pdf_to_markdown", lambda path: "ATS vendor pitch")
    monkeypatch.setattr(runner, "run_pipeline", lambda markdown, **kwargs: DISCARD_RESULT)
    ticket_id = _seed_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "discarded"
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        assert ticket.status == DISCARDED
        assert ticket.classification["document_type"] == "vendor_pitch"
        assert storage.get_metadata(session, ticket_id) is None
        assert storage.get_sections(session, ticket_id) == []


def test_runner_marks_failed_and_re_raises(rfp_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setattr(runner, "convert_pdf_to_markdown", lambda path: "RFP text")

    def explode(markdown, **kwargs):
        raise RuntimeError("pipeline exploded")

    monkeypatch.setattr(runner, "run_pipeline", explode)
    ticket_id = _seed_ticket(rfp_engine, tmp_path)

    with pytest.raises(RuntimeError):
        runner.run_intake(str(ticket_id))

    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        assert ticket.status == FAILED
        assert "RuntimeError: pipeline exploded" in ticket.error_message


def test_runner_skips_terminal_tickets_on_redelivery(rfp_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    ticket_id = _seed_ticket(rfp_engine, tmp_path)
    with Session(rfp_engine) as session:
        ticket = storage.get_ticket(session, ticket_id)
        service.transition_ticket(session, ticket, INTAKE_COMPLETE)

    def must_not_run(*args, **kwargs):
        raise AssertionError("pipeline must not run for a terminal ticket")

    monkeypatch.setattr(runner, "run_pipeline", must_not_run)
    result = runner.run_intake(str(ticket_id))
    assert result["skipped"] is True
    assert result["status"] == INTAKE_COMPLETE


def test_runner_publishes_rfp_created_after_valid_classification(
    rfp_engine, tmp_path, monkeypatch
):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setattr(
        runner, "convert_pdf_to_markdown", lambda path: "# RFP\n\nVantex roles."
    )
    published: list[dict] = []
    monkeypatch.setattr(
        runner,
        "publish_rfp_ticket_created",
        lambda **kwargs: published.append(kwargs) or "1-0",
    )

    def fake_pipeline(markdown, **kwargs):
        kwargs["on_valid_rfp"](
            {
                "classification": CANNED_RESULT["classification"],
                "metadata": CANNED_RESULT["metadata"],
                "routing_plan": CANNED_RESULT["routing_plan"],
            }
        )
        return CANNED_RESULT

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    ticket_id = _seed_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "intake_complete"
    assert len(published) == 1
    payload = published[0]
    assert payload["ticket_id"] == str(ticket_id)
    assert payload["rfp_id"] == f"NXV-RFP-{ticket_id.hex[:8].upper()}"
    assert payload["client_name"] == "Vantex Retail Group"
    assert payload["client_hq"] == "spain"
    assert payload["services_requested"] == ["executive search"]
    assert payload["status"] == "analyzing"
    assert payload["created_at"] is not None


def test_runner_does_not_publish_for_a_discarded_document(
    rfp_engine, tmp_path, monkeypatch
):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path))
    monkeypatch.setattr(runner, "convert_pdf_to_markdown", lambda path: "Vendor pitch")
    published: list[dict] = []
    monkeypatch.setattr(
        runner,
        "publish_rfp_ticket_created",
        lambda **kwargs: published.append(kwargs) or "1-0",
    )
    monkeypatch.setattr(runner, "run_pipeline", lambda markdown, **kwargs: DISCARD_RESULT)
    ticket_id = _seed_ticket(rfp_engine, tmp_path)

    result = runner.run_intake(str(ticket_id))

    assert result["status"] == "discarded"
    assert published == []
