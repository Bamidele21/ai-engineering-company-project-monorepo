"""Unit tests for the RFP classifier agent (happy/edge/failure)."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_intake.classifier import (
    ClassificationError,
    classify_document,
)
from data.pipelines.rfp_intake.json_utils import (
    JsonExtractionError,
    extract_json_object,
)


class FakeLLM:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        return dict(self.response)


FORMAL_MARKDOWN = """
REQUEST FOR PROPOSAL (RFP)

Vantex Retail Group, S.A., headquartered in Madrid, seeks a partner to cover
five mid-management positions through executive search and to deliver a
quarterly leadership training program for 40 participants.
"""

INFORMAL_MARKDOWN = """
Subject: Need help building out our support team ASAP

We are NubeSoft, a SaaS startup in Miami. We need about 12 support agents
covering us 24/7. Could someone put together a proposal for us?
"""

VENDOR_MARKDOWN = """
Subject: Upgrade your ATS with AI-powered candidate matching

Hi there, I wanted to introduce HireStream, our AI-powered applicant tracking
system. Would you be open to a 15-minute demo next week?
"""


def test_formal_rfp_is_accepted():
    llm = FakeLLM(
        {
            "is_rfp": True,
            "confidence": 0.96,
            "reason": "Formal RFP requesting selection and training",
            "document_type": "formal_rfp",
            "detected_services": ["seleccion", "capacitacion"],
            "language": "es",
        }
    )
    result = classify_document(FORMAL_MARKDOWN, llm)
    assert result["is_rfp"] is True
    assert result["detected_services"] == ["seleccion", "capacitacion"]
    assert result["confidence"] == pytest.approx(0.96)
    assert llm.calls[0]["purpose"] == "classification"


def test_informal_email_rfp_is_accepted():
    llm = FakeLLM(
        {
            "is_rfp": True,
            "confidence": 0.84,
            "reason": "Informal request for an outsourced support proposal",
            "document_type": "informal_rfp",
            "detected_services": ["soporte"],
            "language": "en",
        }
    )
    result = classify_document(INFORMAL_MARKDOWN, llm)
    assert result["is_rfp"] is True
    assert result["document_type"] == "informal_rfp"
    assert result["detected_services"] == ["soporte"]


def test_vendor_pitch_is_rejected():
    llm = FakeLLM(
        {
            "is_rfp": False,
            "confidence": 0.99,
            "reason": "HireStream is selling an ATS to Nexova; this is not a client RFP",
            "document_type": "vendor_pitch",
            "detected_services": [],
            "language": "en",
        }
    )
    result = classify_document(VENDOR_MARKDOWN, llm)
    assert result["is_rfp"] is False
    assert result["document_type"] == "vendor_pitch"
    assert "ATS" in result["reason"] or "HireStream" in result["reason"]


def test_unknown_detected_services_are_dropped():
    llm = FakeLLM(
        {
            "is_rfp": True,
            "confidence": "0.5",
            "reason": "",
            "document_type": "",
            "detected_services": ["seleccion", "legal", "soporte"],
            "language": "en",
        }
    )
    result = classify_document(FORMAL_MARKDOWN, llm)
    assert result["detected_services"] == ["seleccion", "soporte"]
    assert result["confidence"] == pytest.approx(0.5)
    assert result["document_type"] == "other"


def test_missing_verdict_raises_instead_of_discarding():
    llm = FakeLLM({"confidence": 0.9, "reason": "no verdict"})
    with pytest.raises(ClassificationError):
        classify_document(FORMAL_MARKDOWN, llm)


def test_empty_document_is_rejected():
    with pytest.raises(ClassificationError):
        classify_document("   \n\n  ", FakeLLM({}))


def test_json_extraction_tolerates_code_fences_and_prose():
    assert extract_json_object('```json\n{"is_rfp": true}\n```') == {"is_rfp": True}
    assert extract_json_object('Here is the verdict: {"a": 1} hope it helps') == {
        "a": 1
    }


def test_json_extraction_failure_is_typed():
    with pytest.raises(JsonExtractionError):
        extract_json_object("not json at all")
