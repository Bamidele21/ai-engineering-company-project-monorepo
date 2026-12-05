"""Recall@3 evaluation for the Nexova RAG knowledge base (Phase 5b).

The evaluation measures the *ranking* quality of ``retrieve()`` independently of
the similarity cutoff: it asks for the top 3 hits with the threshold disabled
(``min_score=-1.0``), then checks whether the expected chunk is among them. The
threshold is validated separately by the answer-level behaviour (off-topic
questions return no context, so the model refuses).

Run from the repository root::

    python -m data.eval.eval_rag
    python -m data.eval.eval_rag --json

Exit code 0 means Recall@3 met the BRIEFING target (>= 80%); 1 means it did not.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.pipelines import rag as pipeline_rag  # noqa: E402

DEFAULT_QUERIES_PATH = Path(__file__).resolve().parent / "test-queries.json"
DEFAULT_K = 3
TARGET_RECALL = 0.80
UNFILTERED_MIN_SCORE = -1.0

RetrieveFn = Callable[..., list[dict[str, Any]]]

_WHITESPACE_RE = re.compile(r"\s+")


def _normalise_text(value: Any) -> str:
    """Collapse source line-wrapping so phrases match across newlines."""

    return _WHITESPACE_RE.sub(" ", str(value)).strip().lower()


def load_queries(path: Path | None = None) -> list[dict[str, Any]]:
    queries_path = path or DEFAULT_QUERIES_PATH
    data = json.loads(queries_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"{queries_path} must contain a non-empty JSON array")

    queries: list[dict[str, Any]] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"query #{index} must be an object")
        question = str(item.get("question", "")).strip()
        source = str(item.get("expected_source_document", "")).strip()
        if not question or not source:
            raise ValueError(
                f"query #{index} needs question and expected_source_document"
            )
        queries.append(
            {
                **item,
                "question": question,
                "expected_source_document": source,
            }
        )
    return queries


def is_relevant(hit: dict[str, Any], expected: dict[str, Any]) -> bool:
    if hit.get("source_document") != expected["expected_source_document"]:
        return False

    contains = str(expected.get("expected_text_contains", "")).strip()
    if contains:
        return _normalise_text(contains) in _normalise_text(
            hit.get("text", "")
        )
    return True


def recall_at_k(
    queries: Sequence[dict[str, Any]],
    retrieve_fn: RetrieveFn,
    *,
    k: int = DEFAULT_K,
) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    for expected in queries:
        hits = retrieve_fn(
            expected["question"],
            k=k,
            min_score=UNFILTERED_MIN_SCORE,
        )
        matched = next(
            (hit for hit in hits if is_relevant(hit, expected)), None
        )
        records.append(
            {
                "question": expected["question"],
                "expected_source_document": expected[
                    "expected_source_document"
                ],
                "relevant_in_top_k": matched is not None,
                "top_sources": [hit.get("source_document") for hit in hits],
            }
        )

    total = len(records)
    correct = sum(1 for record in records if record["relevant_in_top_k"])
    recall = correct / total if total else 0.0
    return {
        "k": k,
        "total": total,
        "correct": correct,
        "recall": recall,
        "target": TARGET_RECALL,
        "passed": recall >= TARGET_RECALL,
        "records": records,
    }


def evaluate(
    queries_path: Path | None = None,
    *,
    retrieve_fn: RetrieveFn | None = None,
    k: int = DEFAULT_K,
) -> dict[str, Any]:
    queries = load_queries(queries_path)
    return recall_at_k(queries, retrieve_fn or pipeline_rag.retrieve, k=k)


def _print_summary(summary: dict[str, Any]) -> None:
    print(f"Recall@{summary['k']} evaluation")
    print("-" * 68)
    for record in summary["records"]:
        status = "PASS" if record["relevant_in_top_k"] else "MISS"
        print(f"[{status}] {record['question']}")
        print(
            "        expected="
            f"{record['expected_source_document']} top={record['top_sources']}"
        )
    print("-" * 68)
    print(
        f"Recall@{summary['k']}: {summary['correct']}/{summary['total']} = "
        f"{summary['recall']:.0%} (target {summary['target']:.0%})"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure Recall@3 for the Nexova RAG knowledge base."
    )
    parser.add_argument(
        "--queries", type=Path, default=DEFAULT_QUERIES_PATH
    )
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the full summary as JSON",
    )
    args = parser.parse_args(argv)

    summary = evaluate(args.queries, k=args.k)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        _print_summary(summary)
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
