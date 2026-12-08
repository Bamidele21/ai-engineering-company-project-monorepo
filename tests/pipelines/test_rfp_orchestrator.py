"""Unit tests for department routing (subset-only, unknown departments)."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_intake.orchestrator import (
    OrchestrationError,
    plan_departments,
)

TRAINING_MARKDOWN = """
Our leadership training program must reach 40 managers every quarter. We need
a partner to design and deliver the workshops.
"""

SUPPORT_MARKDOWN = """
We need 12 support agents covering our customers 24/7 with a clear SLA.
"""

LEGAL_MARKDOWN = """
We need legal consulting services to review a merger agreement.
"""

METADATA = {"client_name": "Vantex", "services_requested": ["corporate training"]}
CLASSIFICATION = {"detected_services": ["capacitacion"]}


class FakeLLM:
    def __init__(self, response):
        self.response = response

    def complete_json(self, **kwargs):
        return dict(self.response)


def test_training_only_rfp_activates_capacitacion_only():
    llm = FakeLLM(
        {
            "departments": [
                {
                    "department_id": "capacitacion",
                    "focus": "Leadership program design",
                    "question_for_owner": "What duration and format?",
                }
            ],
            "unrecognized_departments": [],
            "rationale": "Only training is requested",
        }
    )
    plan = plan_departments(TRAINING_MARKDOWN, METADATA, CLASSIFICATION, llm)
    assert [task["department_id"] for task in plan["departments"]] == ["capacitacion"]
    assert plan["departments"][0]["owner"] == "Elena Vargas"
    assert plan["departments"][0]["extracts"]
    assert all(
        extract in TRAINING_MARKDOWN for extract in plan["departments"][0]["extracts"]
    )


def test_all_three_selected_without_evidence_is_corrected():
    llm = FakeLLM(
        {
            "departments": [
                {"department_id": "seleccion", "focus": "", "question_for_owner": ""},
                {"department_id": "capacitacion", "focus": "", "question_for_owner": ""},
                {"department_id": "soporte", "focus": "Support staffing", "question_for_owner": ""},
            ],
            "unrecognized_departments": [],
            "rationale": "Model defaulted to all three",
        }
    )
    plan = plan_departments(
        SUPPORT_MARKDOWN,
        {"services_requested": ["customer support"]},
        {"detected_services": ["soporte"]},
        llm,
    )
    assert [task["department_id"] for task in plan["departments"]] == ["soporte"]
    assert any("no document evidence" in item for item in plan["unrecognized_departments"])


def test_unknown_department_is_recorded_not_activated():
    llm = FakeLLM(
        {
            "departments": [],
            "unrecognized_departments": ["legal"],
            "rationale": "Legal is outside Nexova's services",
        }
    )
    plan = plan_departments(
        TRAINING_MARKDOWN,
        {"services_requested": ["legal", "corporate training"]},
        {"detected_services": ["capacitacion"]},
        llm,
    )
    assert [task["department_id"] for task in plan["departments"]] == ["capacitacion"]
    assert "legal" in plan["unrecognized_departments"]


def test_valid_rfp_for_unsupported_service_yields_zero_departments():
    llm = FakeLLM(
        {
            "departments": [],
            "unrecognized_departments": ["legal"],
            "rationale": "No Nexova service requested",
        }
    )
    plan = plan_departments(
        LEGAL_MARKDOWN,
        {"services_requested": ["legal consulting"]},
        {"detected_services": []},
        llm,
    )
    assert plan["departments"] == []
    assert "legal" in plan["unrecognized_departments"]


def test_malformed_orchestrator_response_raises():
    with pytest.raises(OrchestrationError):
        plan_departments(
            TRAINING_MARKDOWN,
            METADATA,
            CLASSIFICATION,
            FakeLLM({"rationale": "missing departments"}),
        )
