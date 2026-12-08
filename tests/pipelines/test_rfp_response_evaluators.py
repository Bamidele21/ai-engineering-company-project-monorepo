"""Evaluator tests: readability, relevance, feedback and EvaluationResult shape."""

from __future__ import annotations

from data.pipelines.rfp_intake.llm import LLMOutputError
from data.pipelines.rfp_response.evaluators import (
    compose_evaluation,
    deterministic_missing_aspects,
    evaluate_readability,
    evaluate_relevance,
)

SENTENCE = "Nexova will deliver this service with clear milestones and measurable outcomes."
GOOD_TEXT = " ".join([SENTENCE] * 8)


class FakeLLM:
    def __init__(self, response=None, error=None):
        self.response = response or {}
        self.error = error
        self.calls: list[dict] = []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return dict(self.response)


def fake_metrics(**overrides):
    values = {
        "metrics_available": True,
        "flesch_reading_ease": 60.0,
        "flesch_kincaid_grade": 10.0,
        "word_count": len(GOOD_TEXT.split()),
        "gunning_fog": 12.0,
    }
    values.update(overrides)
    return lambda _text: values


def test_readability_passes_a_substantive_simple_section():
    result = evaluate_readability(GOOD_TEXT, metrics_fn=fake_metrics())
    assert result["pass"] is True
    assert result["score"] == 60.0


def test_readability_fails_a_short_section():
    result = evaluate_readability("Too short.", metrics_fn=fake_metrics(word_count=2))
    assert result["pass"] is False
    assert "minimum" in result["details"]["message"]


def test_readability_uses_deterministic_proxies_when_metrics_are_unavailable():
    result = evaluate_readability(
        GOOD_TEXT,
        metrics_fn=fake_metrics(
            metrics_available=False, flesch_reading_ease=None, flesch_kincaid_grade=None
        ),
    )
    assert result["pass"] is True
    assert "deterministic proxies" in (result["details"]["note"] or "").lower()


def test_readability_skips_english_formulas_for_a_spanish_section():
    result = evaluate_readability(
        GOOD_TEXT,
        language="es",
        metrics_fn=fake_metrics(flesch_reading_ease=12.0, flesch_kincaid_grade=22.0),
    )
    assert result["pass"] is True
    assert result["details"]["thresholds"]["english_metrics_applied"] is False
    assert "language=es" in (result["details"]["note"] or "")


def test_relevance_reports_missing_department_topics():
    result = evaluate_relevance(
        "We will support your customers.",
        department_id="soporte",
        metadata={"volume": {"agents": 12}},
        department={"key_aspects": {}, "open_questions": []},
        llm=FakeLLM({"pass": True, "missing_aspects": []}),
    )
    assert result["pass"] is False
    assert any("SLA" in aspect for aspect in result["missing_aspects"])
    assert any("12 agents" in aspect for aspect in result["missing_aspects"])


def test_relevance_unions_deterministic_and_model_missing_aspects():
    draft = (
        "We will staff 12 agents across 24/7 shifts. We commit to a 24-hour response "
        "SLA. Pricing is to be confirmed. All Nexova engagements include our standard "
        "90-day satisfaction guarantee."
    )
    result = evaluate_relevance(
        draft,
        department_id="soporte",
        metadata={"volume": {"agents": 12}},
        department={"key_aspects": {}, "open_questions": []},
        llm=FakeLLM({"pass": False, "missing_aspects": ["a named account manager"]}),
    )
    assert result["pass"] is False
    assert "a named account manager" in result["missing_aspects"]


def test_relevance_treats_pending_pricing_as_addressed():
    draft = (
        "We will staff 12 agents across 24/7 shifts. We commit to a 24-hour response "
        "SLA. The programme fee is to be confirmed by Sales. All Nexova engagements "
        "include our standard 90-day satisfaction guarantee."
    )
    result = evaluate_relevance(
        draft,
        department_id="soporte",
        metadata={"volume": {"agents": 12}},
        department={"key_aspects": {}, "open_questions": ["Confirm pricing."]},
        llm=FakeLLM({"pass": True, "missing_aspects": []}),
    )
    assert result["pass"] is True


def test_relevance_evaluator_error_is_flagged_without_a_generator_retry_signal():
    result = evaluate_relevance(
        GOOD_TEXT,
        department_id="seleccion",
        metadata={},
        department={"key_aspects": {}, "open_questions": []},
        llm=FakeLLM(error=LLMOutputError("bad JSON")),
    )
    assert result["pass"] is False
    assert result["evaluator_error"] is True


def test_deterministic_volume_check_finds_the_rfp_number():
    missing = deterministic_missing_aspects(
        "We will staff 8 agents.",
        department_id="soporte",
        metadata={"volume": {"agents": 12}},
    )
    assert any("12 agents" in aspect for aspect in missing)


def test_compose_evaluation_matches_the_required_shape():
    readability = {
        "pass": False,
        "score": 28.0,
        "details": {"message": "Flesch Reading Ease is 28 (minimum 40)."},
    }
    relevance = {"pass": False, "missing_aspects": ["estimated time-to-close"]}
    compliance = {
        "pass": False,
        "rule_ids": ["satisfaction-guarantee-90d"],
        "violations": [
            {
                "rule_id": "exec-search-min-15-business-days",
                "message": "Below the 15-business-day minimum.",
            }
        ],
    }
    evaluation = compose_evaluation(
        ticket_id="t-1",
        department_id="seleccion",
        attempt=3,
        max_attempts=3,
        draft="draft",
        readability=readability,
        relevance=relevance,
        compliance=compliance,
    )
    assert set(
        [
            "section_id",
            "department_id",
            "readability",
            "relevance",
            "compliance",
            "overall_pass",
            "feedback_for_generator",
        ]
    ).issubset(evaluation)
    assert evaluation["section_id"] == "t-1:seleccion"
    assert evaluation["overall_pass"] is False
    assert evaluation["review_status"] == "needs_human_review"
    assert "exec-search-min-15-business-days" in evaluation["feedback_for_generator"]
    assert "estimated time-to-close" in evaluation["feedback_for_generator"]
