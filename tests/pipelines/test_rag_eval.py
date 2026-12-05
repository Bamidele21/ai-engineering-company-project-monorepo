"""Tests for the Phase 5b Recall@3 evaluation harness."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.eval import eval_rag
from data.process import rag


def _hit(source_document: str, text: str = "") -> dict:
    return {"source_document": source_document, "text": text}


# --------------------------------------------------------------------------- #
# Query set integrity
# --------------------------------------------------------------------------- #


def test_test_queries_cover_every_source_document_with_at_least_eight():
    queries = eval_rag.load_queries()

    assert len(queries) >= 8
    sources = {query["expected_source_document"] for query in queries}
    assert sources == set(rag.SOURCE_DOCUMENTS.values())


def test_at_least_two_queries_are_real_objections():
    queries = eval_rag.load_queries()

    objections = [
        query
        for query in queries
        if query["expected_source_document"] == "objection-handling"
    ]
    assert len(objections) >= 2


def test_load_queries_rejects_malformed_file(tmp_path):
    path = tmp_path / "queries.json"
    path.write_text(json.dumps({"question": "not a list"}), encoding="utf-8")

    with pytest.raises(ValueError):
        eval_rag.load_queries(path)


def test_load_queries_rejects_missing_expected_source(tmp_path):
    path = tmp_path / "queries.json"
    path.write_text(
        json.dumps([{"question": "no source"}]), encoding="utf-8"
    )

    with pytest.raises(ValueError):
        eval_rag.load_queries(path)


# --------------------------------------------------------------------------- #
# Relevance matching
# --------------------------------------------------------------------------- #


def test_is_relevant_matches_source_and_expected_text():
    expected = {
        "expected_source_document": "pricing-model",
        "expected_text_contains": "6,200",
    }

    assert eval_rag.is_relevant(
        _hit("pricing-model", "8-week program: starting at 6,200 USD"), expected
    )
    assert not eval_rag.is_relevant(
        _hit("pricing-model", "12-week program: 8,900 USD"), expected
    )
    assert not eval_rag.is_relevant(
        _hit("service-lines", "8-week program: 6,200 USD"), expected
    )


def test_is_relevant_without_text_constraint_only_checks_source():
    expected = {"expected_source_document": "service-lines"}

    assert eval_rag.is_relevant(_hit("service-lines", "anything"), expected)
    assert not eval_rag.is_relevant(_hit("pricing-model", "anything"), expected)


def test_is_relevant_matches_phrases_split_across_source_lines():
    expected = {
        "expected_source_document": "objection-handling",
        "expected_text_contains": "6-month replacement guarantee",
    }
    wrapped = _hit(
        "objection-handling",
        "the fee includes the 6-month replacement\nguarantee and reference "
        "verification",
    )

    assert eval_rag.is_relevant(wrapped, expected)


# --------------------------------------------------------------------------- #
# Recall computation
# --------------------------------------------------------------------------- #


def test_recall_at_k_passes_when_relevant_chunk_is_in_top_k():
    calls: list[dict] = []

    def fake_retrieve(question, *, k, min_score):
        calls.append({"question": question, "k": k, "min_score": min_score})
        return [_hit("pricing-model", "6,200 USD")]

    queries = [
        {
            "question": "8 week cost?",
            "expected_source_document": "pricing-model",
            "expected_text_contains": "6,200",
        }
    ]

    summary = eval_rag.recall_at_k(queries, fake_retrieve, k=3)

    assert summary["correct"] == 1
    assert summary["recall"] == 1.0
    assert summary["passed"] is True
    assert calls[0]["k"] == 3
    assert calls[0]["min_score"] == eval_rag.UNFILTERED_MIN_SCORE


def test_recall_at_k_counts_misses_and_partial_recall():
    def fake_retrieve(question, *, k, min_score):
        if question == "hit":
            return [_hit("pricing-model", "6,200 USD")]
        return [_hit("service-lines", "wrong")]

    queries = [
        {"question": "hit", "expected_source_document": "pricing-model"},
        {"question": "miss", "expected_source_document": "pricing-model"},
    ]

    summary = eval_rag.recall_at_k(queries, fake_retrieve)

    assert summary["correct"] == 1
    assert summary["total"] == 2
    assert summary["recall"] == 0.5
    assert summary["passed"] is False
    assert [record["relevant_in_top_k"] for record in summary["records"]] == [
        True,
        False,
    ]


def test_recall_at_k_handles_zero_hits():
    summary = eval_rag.recall_at_k(
        [{"question": "q", "expected_source_document": "pricing-model"}],
        lambda question, **kwargs: [],
    )

    assert summary["correct"] == 0
    assert summary["recall"] == 0.0


# --------------------------------------------------------------------------- #
# CLI exit codes
# --------------------------------------------------------------------------- #


def test_main_returns_zero_when_target_met(monkeypatch):
    monkeypatch.setattr(
        eval_rag,
        "evaluate",
        lambda *args, **kwargs: {
            "k": 3,
            "total": 10,
            "correct": 9,
            "recall": 0.9,
            "target": 0.8,
            "passed": True,
            "records": [],
        },
    )

    assert eval_rag.main([]) == 0


def test_main_returns_one_when_target_missed(monkeypatch):
    monkeypatch.setattr(
        eval_rag,
        "evaluate",
        lambda *args, **kwargs: {
            "k": 3,
            "total": 10,
            "correct": 5,
            "recall": 0.5,
            "target": 0.8,
            "passed": False,
            "records": [],
        },
    )

    assert eval_rag.main([]) == 1
