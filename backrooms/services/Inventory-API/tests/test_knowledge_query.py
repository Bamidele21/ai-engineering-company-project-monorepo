"""Tests for ``POST /knowledge/query``.

The router must: reuse ``data.pipelines.rag.query()`` (no duplicated logic),
return only the generated answer string, and map failures to safe HTTP errors.
"""

from __future__ import annotations

import services.knowledge.router as knowledge_router


def test_query_returns_only_the_generated_answer(inventory_client, auth_headers, monkeypatch):
    seen: dict = {}

    def fake_query(question: str) -> str:
        seen["question"] = question
        return "The 8-week programme starts at 6,200 USD."

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query",
        json={"question": "How much does an 8-week program cost?"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == {
        "answer": "The 8-week programme starts at 6,200 USD."
    }
    assert set(response.json()) == {"answer"}
    assert seen["question"] == "How much does an 8-week program cost?"


def test_query_trims_surrounding_whitespace(inventory_client, auth_headers, monkeypatch):
    seen: dict = {}

    def fake_query(question: str) -> str:
        seen["question"] = question
        return "ok"

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query",
        json={"question": "   cost of training?   "},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert seen["question"] == "cost of training?"


def test_query_rejects_blank_question(inventory_client, auth_headers, monkeypatch):
    called = {"value": False}

    def fake_query(question: str) -> str:  # pragma: no cover - must not run
        called["value"] = True
        return "should not be called"

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    blank = inventory_client.post(
        "/knowledge/query", json={"question": "   "}, headers=auth_headers
    )
    missing = inventory_client.post(
        "/knowledge/query", json={}, headers=auth_headers
    )

    assert blank.status_code == 422
    assert missing.status_code == 422
    assert called["value"] is False


def test_query_maps_pipeline_errors_to_503(inventory_client, auth_headers, monkeypatch):
    def fake_query(question: str) -> str:
        raise RuntimeError("upstream boom")

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query", json={"question": "anything"}, headers=auth_headers
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Knowledge base unavailable"}
    assert "boom" not in response.text


def test_query_maps_validation_errors_to_422(inventory_client, auth_headers, monkeypatch):
    def fake_query(question: str) -> str:
        raise ValueError("question must not be blank")

    monkeypatch.setattr(knowledge_router, "query", fake_query)

    response = inventory_client.post(
        "/knowledge/query", json={"question": "anything"}, headers=auth_headers
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "question must not be blank"}


def test_query_requires_authentication(inventory_client):
    """The RAG endpoint is an internal-knowledge oracle: no token, no answer."""

    response = inventory_client.post(
        "/knowledge/query", json={"question": "What is the fee floor?"}
    )

    assert response.status_code == 401
