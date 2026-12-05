"""Tests for ``POST /knowledge/query``.

The router must: reuse ``data.pipelines.rag.query()`` (no duplicated logic),
return only the generated answer string, and map failures to safe HTTP errors.
"""

from __future__ import annotations

import services.knowledge.router as knowledge_router


def test_query_returns_only_the_generated_answer(inventory_client, monkeypatch):
    seen: dict = {}

    def fake_query(question: str) -> str:
        seen["question"] = question
        return "The 8-week programme starts at 6,200 USD."

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query",
        json={"question": "How much does an 8-week program cost?"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "answer": "The 8-week programme starts at 6,200 USD."
    }
    assert set(response.json()) == {"answer"}
    assert seen["question"] == "How much does an 8-week program cost?"


def test_query_trims_surrounding_whitespace(inventory_client, monkeypatch):
    seen: dict = {}

    def fake_query(question: str) -> str:
        seen["question"] = question
        return "ok"

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query", json={"question": "   cost of training?   "}
    )

    assert response.status_code == 200
    assert seen["question"] == "cost of training?"


def test_query_rejects_blank_question(inventory_client, monkeypatch):
    called = {"value": False}

    def fake_query(question: str) -> str:  # pragma: no cover - must not run
        called["value"] = True
        return "should not be called"

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    blank = inventory_client.post(
        "/knowledge/query", json={"question": "   "}
    )
    missing = inventory_client.post("/knowledge/query", json={})

    assert blank.status_code == 422
    assert missing.status_code == 422
    assert called["value"] is False


def test_query_maps_pipeline_errors_to_503(inventory_client, monkeypatch):
    def fake_query(question: str) -> str:
        raise RuntimeError("upstream boom")

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query", json={"question": "anything"}
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Knowledge base unavailable"}
    assert "boom" not in response.text


def test_query_maps_validation_errors_to_422(inventory_client, monkeypatch):
    def fake_query(question: str) -> str:
        raise ValueError("question must not be blank")

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query", json={"question": "anything"}
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "question must not be blank"}
