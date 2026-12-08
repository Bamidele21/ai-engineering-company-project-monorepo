"""Unit tests for metadata normalization (HQ/currency, missing fields)."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_intake.metadata import MetadataError, extract_metadata

MARKDOWN = "Vantex Retail Group in Madrid requests five roles and a training program."


class FakeLLM:
    def __init__(self, response):
        self.response = response

    def complete_json(self, **kwargs):
        return dict(self.response)


def test_metadata_normalizes_spain_and_filters_irrelevant_missing_fields():
    llm = FakeLLM(
        {
            "client_name": "Vantex Retail Group",
            "client_hq_raw": "Madrid, Spain",
            "services_requested": ["executive search", "corporate training"],
            "scope": "Five roles and a leadership program",
            "deadline": "August 18, 2026",
            "budget_range": None,
            "volume": {"roles": 5, "agents": None, "training_participants": 40},
            "language": "es",
            "departments_needed": ["seleccion", "capacitacion"],
            "missing_fields": ["budget_range", "volume.agents", "volume.shifts"],
        }
    )
    result = extract_metadata(MARKDOWN, {"is_rfp": True}, llm)
    assert result["client_hq"] == "spain"
    assert result["currency"] == "EUR"
    assert result["volume"] == {"roles": 5, "training_participants": 40}
    assert result["missing_fields"] == ["budget_range"]


def test_metadata_normalizes_miami_and_drops_unknown_departments():
    llm = FakeLLM(
        {
            "client_name": "NubeSoft",
            "client_hq_raw": "Miami, FL, USA",
            "services_requested": ["outsourced customer support"],
            "scope": "12 agents covering 24/7",
            "deadline": "August 23rd",
            "budget_range": None,
            "volume": {"agents": 12, "shifts": "24/7"},
            "language": "en",
            "departments_needed": ["soporte", "legal"],
            "missing_fields": [],
        }
    )
    result = extract_metadata(MARKDOWN, {"is_rfp": True}, llm)
    assert result["client_hq"] == "miami"
    assert result["currency"] == "USD"
    assert result["departments_needed"] == ["soporte"]


def test_missing_headquarters_is_unknown_and_flagged():
    llm = FakeLLM(
        {
            "client_name": "Acme",
            "client_hq_raw": None,
            "services_requested": ["corporate training"],
            "scope": "Training",
            "deadline": None,
            "budget_range": None,
            "volume": {},
            "language": "en",
            "departments_needed": ["capacitacion"],
            "missing_fields": [],
        }
    )
    result = extract_metadata(MARKDOWN, {"is_rfp": True}, llm)
    assert result["client_hq"] == "unknown"
    assert result["currency"] is None
    assert "client_hq_raw" in result["missing_fields"]


def test_empty_document_raises():
    with pytest.raises(MetadataError):
        extract_metadata("   ", {"is_rfp": True}, FakeLLM({}))
