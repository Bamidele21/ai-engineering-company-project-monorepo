"""Decision classification: explicit labels, never naive text matching."""

from __future__ import annotations

import json
from types import SimpleNamespace

from services.support_agent.memory.confirmation import classify_confirmation
from services.support_agent.memory.models import Decision, PendingProposal


class _Completions:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))]
        )


class _Client:
    model_name = "test-model"

    def __init__(self, content):
        self.chat = SimpleNamespace(completions=_Completions(content))


def _pending() -> PendingProposal:
    return PendingProposal(
        proposal_id="prop-1",
        conversation_id="conv-1",
        kind="corrected_escalation_procedure",
        business_line="support_outsourcing",
        text="Payroll tickets now resolve in 24 hours.",
        normalized_key="fp",
        originating_message="payroll 24h",
        proposed_at="2026-12-06T00:00:00+00:00",
    )


def _payload(**overrides):
    base = {
        "decision": "approve",
        "edited_text": None,
        "remainder_question": None,
        "reason": "explicit",
    }
    base.update(overrides)
    return json.dumps(base)


def test_deterministic_approve_and_reject(monkeypatch):
    monkeypatch.setenv("AGENT_MEMORY_LLM_DISABLED", "1")

    assert classify_confirmation("yes", _pending()).decision == Decision.APPROVE.value
    assert classify_confirmation("No thanks", _pending()).decision == Decision.REJECT.value


def test_naive_yes_inside_sentence_is_not_approval(monkeypatch):
    monkeypatch.setenv("AGENT_MEMORY_LLM_DISABLED", "1")

    result = classify_confirmation(
        "Yesterday I said yes to something else entirely.", _pending()
    )

    assert result.decision == Decision.AMBIGUOUS.value


def test_approval_with_remainder_question(monkeypatch):
    monkeypatch.setenv("AGENT_MEMORY_LLM_DISABLED", "1")

    result = classify_confirmation(
        "yes, and what is the standard SLA?", _pending()
    )

    assert result.decision == Decision.APPROVE.value
    assert result.remainder_question


def test_llm_edit_requires_edited_text(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)

    edited = classify_confirmation(
        "make it 12 hours",
        _pending(),
        client=_Client(_payload(decision="edit", edited_text="Payroll tickets now resolve in 12 hours.")),
    )
    assert edited.decision == Decision.EDIT.value
    assert "12 hours" in edited.edited_text

    missing = classify_confirmation(
        "make it 12 hours", _pending(), client=_Client(_payload(decision="edit"))
    )
    assert missing.decision == Decision.AMBIGUOUS.value


def test_llm_unrelated_and_ambiguous_labels(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)

    unrelated = classify_confirmation(
        "What is the capital of France?",
        _pending(),
        client=_Client(_payload(decision="unrelated")),
    )
    ambiguous = classify_confirmation(
        "hmm maybe", _pending(), client=_Client(_payload(decision="ambiguous"))
    )

    assert unrelated.decision == Decision.UNRELATED.value
    assert ambiguous.decision == Decision.AMBIGUOUS.value


def test_llm_failure_falls_back_to_deterministic(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)
    client = _Client("not json")

    result = classify_confirmation("yes", _pending(), client=client)

    assert result.decision == Decision.APPROVE.value
