"""Self-evaluation parsing and guard integration."""

from __future__ import annotations

import json
from types import SimpleNamespace

from services.support_agent.memory.self_eval import evaluate_memory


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


def _payload(**overrides):
    base = {
        "should_propose": True,
        "kind": "corrected_escalation_procedure",
        "business_line": "support_outsourcing",
        "fact": "Payroll tickets for retail clients now resolve in 24 hours.",
        "reason": "corrected SLA",
    }
    base.update(overrides)
    return json.dumps(base)


def test_proposes_a_valid_fact(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)
    client = _Client(_payload())

    result = evaluate_memory("payroll now resolves in 24h", "noted", client=client)

    assert result.proposal is not None
    assert result.proposal.kind == "corrected_escalation_procedure"
    assert result.proposal.normalized_key


def test_no_proposal_when_model_says_not_memorable(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)
    client = _Client(_payload(should_propose=False, fact=None))

    result = evaluate_memory("how many open tickets are there?", "5", client=client)

    assert result.proposal is None
    assert result.reason == "not_memorable"


def test_malformed_output_never_proposes(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)
    client = _Client("this is not json")

    result = evaluate_memory("q", "a", client=client)

    assert result.proposal is None
    assert result.reason == "parse_error"


def test_forbidden_fact_is_blocked_with_reason(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)
    client = _Client(
        _payload(
            kind="client_preference",
            business_line="headhunting",
            fact="Interview notes for the candidate mention a strong rating.",
        )
    )

    result = evaluate_memory("candidate notes", "ok", client=client)

    assert result.proposal is None
    assert result.blocked_reason == "candidate_personal_data"
    assert result.candidate_text


def test_invalid_kind_is_rejected(monkeypatch):
    monkeypatch.delenv("AGENT_MEMORY_LLM_DISABLED", raising=False)
    client = _Client(_payload(kind="random_kind"))

    result = evaluate_memory("q", "a", client=client)

    assert result.proposal is None
    assert result.reason == "invalid_payload"


def test_disabled_returns_none_without_calling_model(monkeypatch):
    monkeypatch.setenv("AGENT_MEMORY_LLM_DISABLED", "1")
    client = _Client(_payload())

    result = evaluate_memory("q", "a", client=client)

    assert result.proposal is None
    assert result.reason == "disabled"
    assert client.chat.completions.calls == []
