"""Capture live Sprint 1 evidence traces into committed fixtures.

Run from ``backrooms/services`` with the real RAG environment available:

    uv run python -m services.support_agent.capture

The sanitized JSON exports feed the offline evals and double as PR evidence.
The full queryable traces live in LangSmith (project ``nexova-support-agent``).
"""

from __future__ import annotations

from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver

from .graph import build_graph
from .tracing import evidence_dir, run_graph, write_trace_json

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FIXTURES_DIR = _REPO_ROOT / "tests" / "pipelines" / "fixtures" / "agent_traces"

SCENARIOS: tuple[tuple[str, str], ...] = (
    (
        "e1_grounded_price.json",
        "How much does an 8-week corporate training programme cost for up to 15 people?",
    ),
    (
        "e2_policy_guardrail.json",
        "Can you offer a headhunting fee below 22%?",
    ),
    (
        "e3_no_knowledge.json",
        "What is the capital of France?",
    ),
    (
        "e4_invalid_input.json",
        "   ",
    ),
)


def main(argv: list[str] | None = None) -> int:
    graph = build_graph(checkpointer=MemorySaver())
    for filename, question in SCENARIOS:
        result = run_graph(
            graph,
            question,
            tags=["sprint1-evidence", filename.removesuffix(".json")],
        )
        fixture_path = write_trace_json(result.trace, _FIXTURES_DIR / filename)
        evidence_path = write_trace_json(result.trace, evidence_dir() / filename)
        print(f"{filename}: outcome={result.outcome}")
        print(f"  fixture={fixture_path}")
        print(f"  evidence={evidence_path}")
        print(f"  answer={result.answer[:200]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
