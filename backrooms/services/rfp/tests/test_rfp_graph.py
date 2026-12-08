"""Graph tests: discard path, parallel fan-out, zero departments, topology."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_intake.departments import DEPARTMENT_IDS
from data.pipelines.rfp_intake.graph import (
    GraphContractError,
    build_graph,
    validate_topology,
)

MARKDOWN = """REQUEST FOR PROPOSAL

Vantex Retail Group in Madrid needs an executive search for 5 mid-management roles within 3 weeks.

The company also needs a quarterly leadership training program for 40 participants.
"""

LEGAL_MARKDOWN = """
We need legal consulting services to review a merger agreement.
"""

SELECTION_QUOTE = (
    "Vantex Retail Group in Madrid needs an executive search for 5 "
    "mid-management roles within 3 weeks."
)
TRAINING_QUOTE = (
    "The company also needs a quarterly leadership training program for 40 participants."
)


class FakeLLM:
    def __init__(self, *, discard: bool = False, zero_departments: bool = False):
        self.discard = discard
        self.zero_departments = zero_departments
        self.calls: list[dict] = []

    def complete_json(
        self,
        *,
        purpose,
        system,
        user,
        temperature=0.0,
        max_tokens=1200,
        feedback=None,
    ):
        self.calls.append({"purpose": purpose, "user": user, "feedback": feedback})
        if purpose == "classification":
            if self.discard:
                return {
                    "is_rfp": False,
                    "confidence": 0.99,
                    "reason": "Vendor pitch",
                    "document_type": "vendor_pitch",
                    "detected_services": [],
                    "language": "en",
                }
            detected = [] if self.zero_departments else ["seleccion", "capacitacion"]
            return {
                "is_rfp": True,
                "confidence": 0.97,
                "reason": "Formal RFP",
                "document_type": "formal_rfp",
                "detected_services": detected,
                "language": "en" if self.zero_departments else "es",
            }
        if purpose == "metadata":
            if self.zero_departments:
                return {
                    "client_name": "Acme Corp",
                    "client_hq_raw": "Madrid",
                    "services_requested": ["legal consulting"],
                    "scope": "Legal review",
                    "deadline": None,
                    "budget_range": None,
                    "volume": {},
                    "language": "en",
                    "departments_needed": [],
                    "missing_fields": ["deadline", "budget_range", "volume"],
                }
            return {
                "client_name": "Vantex Retail Group",
                "client_hq_raw": "Madrid",
                "services_requested": ["executive search", "corporate training"],
                "scope": "Five roles and a quarterly leadership program",
                "deadline": "August 18, 2026",
                "budget_range": None,
                "volume": {"roles": 5, "training_participants": 40},
                "language": "es",
                "departments_needed": ["seleccion", "capacitacion"],
                "missing_fields": ["budget_range"],
            }
        if purpose == "orchestration":
            if self.zero_departments:
                return {
                    "departments": [],
                    "unrecognized_departments": ["legal"],
                    "rationale": "Legal is not a Nexova service",
                }
            return {
                "departments": [
                    {
                        "department_id": "seleccion",
                        "focus": "Executive search",
                        "question_for_owner": "What is the time-to-close?",
                    },
                    {
                        "department_id": "capacitacion",
                        "focus": "Leadership program",
                        "question_for_owner": "What duration and format?",
                    },
                ],
                "unrecognized_departments": [],
                "rationale": "Both services are explicitly requested",
            }
        if purpose.startswith("department_worker:"):
            department_id = purpose.split(":", 1)[1]
            if department_id == "seleccion":
                return {
                    "summary": "Executive search for 5 mid-management roles.",
                    "what_nexova_needs": ["Role profiles"],
                    "volume_figures": {"roles": 5},
                    "estimated_effort": "3 weeks to shortlist",
                    "open_questions": ["What seniority mix?"],
                    "source_quotes": [SELECTION_QUOTE],
                }
            return {
                "summary": "Quarterly leadership training for 40 participants.",
                "what_nexova_needs": ["Program duration", "Delivery format"],
                "volume_figures": {"training_participants": 40},
                "estimated_effort": "Quarterly cohort",
                "open_questions": ["On-site or remote?"],
                "source_quotes": [TRAINING_QUOTE],
            }
        if purpose == "synthesis":
            return {
                "summary": "Vantex needs selection and training inputs.",
                "what_to_ask": [
                    {
                        "department_id": "seleccion",
                        "owner": "Javier Almeida",
                        "ask": "Role profiles and time-to-close",
                    },
                    {
                        "department_id": "capacitacion",
                        "owner": "Elena Vargas",
                        "ask": "Duration and delivery format",
                    },
                ],
                "coordination_notes": ["Budget range not stated"],
                "unknown_departments": [],
            }
        raise AssertionError(f"unexpected purpose {purpose}")


def test_graph_runs_parallel_workers_and_merges_sections():
    llm = FakeLLM()
    result = build_graph(llm).invoke(
        {
            "ticket_id": "ticket-1",
            "rfp_id": "NXV-RFP-1",
            "markdown": MARKDOWN,
            "readability": {"word_count": 30},
        }
    )
    sections = sorted(result["department_sections"], key=lambda item: item["department_id"])
    assert [section["department_id"] for section in sections] == [
        "capacitacion",
        "seleccion",
    ]
    assert result["outcome"] == "synthesized"
    assert result["synthesis"]["what_to_ask"]

    worker_calls = [
        call for call in llm.calls if call["purpose"].startswith("department_worker:")
    ]
    assert len(worker_calls) == 2
    for call in worker_calls:
        extracts = call["user"].split("Department-relevant extracts:")[-1].lower()
        if call["purpose"].endswith("seleccion"):
            assert "executive search" in extracts
            assert "leadership training program" not in extracts
        else:
            assert "leadership training program" in extracts
            assert "executive search" not in extracts


def test_graph_discard_path_skips_metadata_and_workers():
    llm = FakeLLM(discard=True)
    result = build_graph(llm).invoke(
        {"ticket_id": "ticket-2", "markdown": MARKDOWN, "readability": {}}
    )
    assert result["outcome"] == "discarded"
    assert not result.get("department_sections")
    purposes = {call["purpose"] for call in llm.calls}
    assert purposes == {"classification"}


def test_zero_supported_departments_still_synthesizes_an_escalation():
    llm = FakeLLM(zero_departments=True)
    result = build_graph(llm).invoke(
        {"ticket_id": "ticket-3", "markdown": LEGAL_MARKDOWN, "readability": {}}
    )
    assert not result.get("department_sections")
    assert "No supported Nexova department" in result["synthesis"]["summary"]
    assert result["synthesis"]["unknown_departments"] == ["legal"]
    assert "synthesis" not in {
        call["purpose"] for call in llm.calls
    }  # deterministic fallback, no model call


def test_topology_validator_rejects_unknown_destinations():
    with pytest.raises(GraphContractError):
        validate_topology(("classify",), {"classify": {"x": "missing"}})


def test_catalog_has_exactly_the_briefing_departments():
    assert DEPARTMENT_IDS == ("seleccion", "capacitacion", "soporte")


def test_valid_rfp_callback_fires_once_before_department_workers():
    from data.pipelines.rfp_intake.flow import run_pipeline

    llm = FakeLLM()
    notifications: list[dict] = []
    workers_running_at_callback: list[int] = []

    def on_valid_rfp(result: dict) -> None:
        notifications.append(result)
        workers_running_at_callback.append(
            sum(
                call["purpose"].startswith("department_worker:")
                for call in llm.calls
            )
        )

    result = run_pipeline(MARKDOWN, llm=llm, on_valid_rfp=on_valid_rfp)

    assert result["is_rfp"] is True
    assert len(notifications) == 1
    assert workers_running_at_callback == [0]
    assert notifications[0]["metadata"]["departments_needed"] == [
        "seleccion",
        "capacitacion",
    ]
    assert notifications[0]["metadata"]["client_name"] == "Vantex Retail Group"
    assert notifications[0]["routing_plan"]["departments"]


def test_discard_path_never_notifies():
    from data.pipelines.rfp_intake.flow import run_pipeline

    notifications: list[dict] = []
    result = run_pipeline(
        MARKDOWN,
        llm=FakeLLM(discard=True),
        on_valid_rfp=notifications.append,
    )

    assert result["is_rfp"] is False
    assert notifications == []


def test_zero_department_rfp_still_notifies_once():
    from data.pipelines.rfp_intake.flow import run_pipeline

    notifications: list[dict] = []
    run_pipeline(
        LEGAL_MARKDOWN,
        llm=FakeLLM(zero_departments=True),
        on_valid_rfp=notifications.append,
    )

    assert len(notifications) == 1
    assert notifications[0]["metadata"]["departments_needed"] == []


def test_failing_notification_callback_does_not_fail_intake():
    from data.pipelines.rfp_intake.flow import run_pipeline

    def explode(_result: dict) -> None:
        raise RuntimeError("notification bus unavailable")

    result = run_pipeline(MARKDOWN, llm=FakeLLM(), on_valid_rfp=explode)

    assert result["is_rfp"] is True
    assert result["sections"]
    assert result["synthesis"]["what_to_ask"]
