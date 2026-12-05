"""Shared fakes for the support-agent tests."""

from __future__ import annotations

from typing import Any

PRICING_CONTEXT = [
    {
        "source_document": "pricing-model",
        "section": "Corporate training",
        "text": "8-week program: starting at 6,200 USD for groups of up to 15 people.",
        "score": 0.91,
    }
]


def make_retrieve(context: list[dict[str, Any]] | None = None):
    calls: list[str] = []

    def fake_retrieve(question: str, **_: Any):
        calls.append(question)
        return list(PRICING_CONTEXT if context is None else context)

    fake_retrieve.calls = calls  # type: ignore[attr-defined]
    return fake_retrieve


def make_generate(answer: str = "The 8-week programme starts at 6,200 USD for up to 15 people."):
    calls: list[tuple[str, list[dict[str, Any]]]] = []

    def fake_generate(question: str, context):
        calls.append((question, list(context)))
        return answer

    fake_generate.calls = calls  # type: ignore[attr-defined]
    return fake_generate
