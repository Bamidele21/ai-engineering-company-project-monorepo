"""Backend tests for the Part 2 parent graph and generator-evaluator loop."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_response import evaluators
from data.pipelines.rfp_response.flow import (
    ResponseInputError,
    run_response_pipeline,
)


def _fake_metrics(text: str) -> dict:
    return {
        "metrics_available": True,
        "flesch_reading_ease": 60.0,
        "flesch_kincaid_grade": 10.0,
        "word_count": len(text.split()),
        "gunning_fog": 12.0,
    }


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("RFP_RESPONSE_KB_ENABLED", "0")
    monkeypatch.setattr(evaluators, "compute_readability", _fake_metrics)


FILLER = (
    "This proposal explains the approach clearly and gives the client a concrete "
    "plan with measurable outcomes and named responsibilities. "
)

GOOD_SELECTION = (
    "## Talent Selection - Vantex Retail Group\n"
    "We will fill 5 mid-management roles through executive search. Our delivery "
    "averages 8 weeks (40 business days); we never commit to a time-to-close "
    "shorter than 15 business days. Consulting effort is 60 hours. Our fee is "
    "22% of gross annual salary. All Nexova engagements include our standard "
    "90-day satisfaction guarantee. We previously supported a retail-sector "
    "client.\n\n" + FILLER * 3
)

GOOD_TRAINING = (
    "## Corporate Training - Vantex Retail Group\n"
    "We will deliver an 8-week leadership programme in a hybrid format for 40 "
    "participants. The programme combines workshops, case studies, and live "
    "sessions. The programme fee is to be confirmed in EUR by Sales and Finance. "
    "All Nexova engagements include our standard 90-day satisfaction guarantee. "
    "We previously supported a retail-sector client.\n\n" + FILLER * 3
)

GOOD_SUPPORT = (
    "## Customer Support - NubeSoft\n"
    "We will staff 12 agents across 24/7 shifts for your customers. We commit to "
    "a 24-hour response SLA for every support ticket. Pricing is 1,800 USD per "
    "agent per month, with monthly SLA reporting and escalation. All Nexova "
    "engagements include our standard 90-day satisfaction guarantee. We "
    "previously supported a SaaS-sector client.\n\n" + FILLER * 3
)

BAD_SELECTION = (
    "## Talent Selection - Vantex Retail Group\n"
    "We will fill 5 roles and commit to a 10 business days time-to-close. Our fee "
    "is 4,500 USD.\n\n" + FILLER
)

BAD_SUPPORT = (
    "## Customer Support - NubeSoft\n"
    "We will staff 12 agents across 24/7 shifts. Pricing is 1,800 USD per agent "
    "per month. All Nexova engagements include our standard 90-day satisfaction "
    "guarantee.\n\n" + FILLER * 2
)


def _metadata(client="Vantex Retail Group", hq="spain", currency="EUR", volume=None):
    return {
        "client_name": client,
        "client_hq": hq,
        "currency": currency,
        "services_requested": ["executive search", "corporate training"],
        "volume": volume or {"roles": 5, "training_participants": 40},
        "scope": "Executive search and a leadership programme.",
    }


def _selection_department():
    return {
        "department_id": "seleccion",
        "owner": "Javier Almeida",
        "key_aspects": {
            "summary": "Executive search for 5 mid-management roles.",
            "what_nexova_needs": ["Role profiles", "Time-to-close"],
            "volume_figures": {"roles": 5},
        },
        "open_questions": ["What seniority mix is required?"],
    }


def _training_department():
    return {
        "department_id": "capacitacion",
        "owner": "Elena Vargas",
        "key_aspects": {
            "summary": "Leadership programme for 40 participants.",
            "what_nexova_needs": ["Programme design", "Duration and format"],
            "volume_figures": {"training_participants": 40},
        },
        "open_questions": [],
    }


def _support_department():
    return {
        "department_id": "soporte",
        "owner": "Roberto Díaz",
        "key_aspects": {
            "summary": "24/7 support with 12 agents.",
            "what_nexova_needs": ["Agent headcount", "Response SLA"],
            "volume_figures": {"agents": 12},
        },
        "open_questions": [],
    }


def _handoff(departments, metadata=None):
    return {
        "schema": "rfp_intake.handoff.v1",
        "ticket_id": "t-1",
        "rfp_id": "NXV-RFP-TEST",
        "status": "intake_complete",
        "metadata": metadata or _metadata(),
        "departments": departments,
        "synthesis": {"summary": "Sales summary", "what_to_ask": []},
        "markdown_path": "data/raw/rfp/t-1/document.md",
        "completed_at": "2026-12-08T00:00:00+00:00",
    }


class ScriptedLLM:
    def __init__(self, drafts, relevance=None):
        self.drafts = {key: list(value) for key, value in drafts.items()}
        self.relevance = {
            key: list(value) for key, value in (relevance or {}).items()
        }
        self.calls: list[dict] = []

    def complete_json(self, **kwargs):
        purpose = kwargs["purpose"]
        self.calls.append(kwargs)
        if purpose.startswith("rfp_response_relevance:"):
            department_id = purpose.split(":", 1)[1]
            queue = self.relevance.get(department_id) or [
                {"pass": True, "missing_aspects": []}
            ]
        else:
            department_id = purpose.split(":", 1)[1]
            queue = self.drafts[department_id]
        if len(queue) == 1:
            return dict(queue[0])
        return dict(queue.pop(0))


def _draft(content):
    return {"content_markdown": content, "open_questions": ["Confirm the start date."]}


def test_two_departments_generate_and_evaluate_with_only_their_section():
    llm = ScriptedLLM(
        {
            "seleccion": [_draft(GOOD_SELECTION)],
            "capacitacion": [_draft(GOOD_TRAINING)],
        }
    )
    result = run_response_pipeline(
        _handoff([_selection_department(), _training_department()]),
        llm=llm,
        max_attempts=2,
    )

    assert [section["department_id"] for section in result["sections"]] == [
        "seleccion",
        "capacitacion",
    ]
    assert result["ticket_needs_human_review"] is False
    assert result["summary"]["passed"] == 2
    for section in result["sections"]:
        evaluation = section["evaluation_result"]
        assert evaluation["overall_pass"] is True
        assert evaluation["readability"]["pass"] is True
        assert evaluation["relevance"]["pass"] is True
        assert evaluation["compliance"]["pass"] is True

    relevance_calls = [
        call for call in llm.calls if call["purpose"].startswith("rfp_response_relevance:")
    ]
    selection_call = next(
        call for call in relevance_calls if call["purpose"].endswith(":seleccion")
    )
    training_call = next(
        call for call in relevance_calls if call["purpose"].endswith(":capacitacion")
    )
    assert "Corporate Training" not in selection_call["user"]
    assert GOOD_TRAINING not in selection_call["user"]
    assert "Talent Selection" not in training_call["user"]
    assert GOOD_SELECTION not in training_call["user"]


def test_retry_feeds_feedback_to_the_generator():
    llm = ScriptedLLM({"seleccion": [_draft(BAD_SELECTION), _draft(GOOD_SELECTION)]})
    result = run_response_pipeline(
        _handoff([_selection_department()]),
        llm=llm,
        max_attempts=2,
    )

    section = result["sections"][0]
    assert section["review_status"] == "passed"
    assert section["iterations"] == 2
    generator_calls = [
        call for call in llm.calls if call["purpose"] == "rfp_response:seleccion"
    ]
    assert len(generator_calls) == 2
    assert "Previous draft" in generator_calls[1]["user"]
    assert "Evaluator feedback" in generator_calls[1]["user"]
    assert "Compliance:" in generator_calls[1]["user"]


def test_exhausted_section_keeps_last_draft_and_needs_human_review():
    llm = ScriptedLLM({"soporte": [_draft(BAD_SUPPORT)]})
    metadata = _metadata("NubeSoft", "miami", "USD", {"agents": 12})
    result = run_response_pipeline(
        _handoff([_support_department()], metadata),
        llm=llm,
        max_attempts=2,
    )

    section = result["sections"][0]
    assert section["review_status"] == "needs_human_review"
    assert section["draft_content"].strip() == BAD_SUPPORT.strip()
    assert section["evaluation_result"]["overall_pass"] is False
    assert section["iterations"] == 2
    assert result["ticket_needs_human_review"] is True


def test_one_department_failure_does_not_block_another():
    llm = ScriptedLLM(
        {
            "seleccion": [_draft(BAD_SELECTION)],
            "capacitacion": [_draft(GOOD_TRAINING)],
        }
    )
    result = run_response_pipeline(
        _handoff([_selection_department(), _training_department()]),
        llm=llm,
        max_attempts=2,
    )

    by_department = {
        section["department_id"]: section for section in result["sections"]
    }
    assert by_department["seleccion"]["review_status"] == "needs_human_review"
    assert by_department["capacitacion"]["review_status"] == "passed"
    assert result["ticket_needs_human_review"] is True
    assert result["summary"]["passed"] == 1
    assert result["summary"]["needs_human_review"] == 1


def test_zero_departments_finishes_needs_human_review_without_llm_calls():
    llm = ScriptedLLM({})
    result = run_response_pipeline(_handoff([]), llm=llm, max_attempts=2)
    assert result["sections"] == []
    assert result["ticket_needs_human_review"] is True
    assert llm.calls == []


def test_handoff_must_be_part1_v1():
    with pytest.raises(ResponseInputError):
        run_response_pipeline(
            {"schema": "something-else", "ticket_id": "t-1", "metadata": {}, "departments": []},
            llm=ScriptedLLM({}),
        )


def test_unknown_department_is_rejected():
    with pytest.raises(ResponseInputError):
        run_response_pipeline(
            _handoff(
                [
                    {
                        "department_id": "legal",
                        "owner": "Nobody",
                        "key_aspects": {},
                        "open_questions": [],
                    }
                ]
            ),
            llm=ScriptedLLM({}),
        )
