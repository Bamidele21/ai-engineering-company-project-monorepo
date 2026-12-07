"""Capture the two required memory cycles as committed evidence.

This script drives the *real* graph and the *real* memory store (in-memory for
reproducibility), with deterministic classifiers and RAG fakes so it needs no
network or credentials. It produces:

* ``docs/langgraph/evidence/memory/*.json`` — sanitized per-turn traces + audit
* ``docs/langgraph/evidence/memory/cycles.md`` — a readable approved/rejected
  cycle walkthrough (plus an ambiguous discard)

Live LLM behaviour for self-evaluation and confirmation is covered by the unit
suites (``test_self_eval.py``, ``test_confirmation.py``).

Run from ``backrooms/services``::

    uv run python -m services.support_agent.capture_memory
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

os.environ.setdefault("MEMORY_BACKEND", "memory")
os.environ["AGENT_MEMORY_LLM_DISABLED"] = "1"
os.environ["AGENT_ROUTING_LLM_DISABLED"] = "1"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["AGENT_CHECKPOINT_DB"] = ""

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from . import memory_nodes, nodes  # noqa: E402
from .graph import build_graph  # noqa: E402
from .memory.consolidation import fingerprint_for  # noqa: E402
from .memory.models import ProposalDecision  # noqa: E402
from .memory.self_eval import MemoryProposal, SelfEvalResult  # noqa: E402
from .memory.store import get_memory_store, reset_memory_store  # noqa: E402
from .tracing import evidence_dir, run_graph, write_trace_json  # noqa: E402

OUTPUT_DIR = evidence_dir() / "memory"
USER_ID = "42"


def _fake_eval(question: str, answer: str, *, client: Any | None = None) -> SelfEvalResult:
    q = (question or "").lower()
    if "payroll" in q and "24 hours" in q:
        text = "Payroll tickets for retail clients now resolve in 24 hours."
        return SelfEvalResult(
            proposal=MemoryProposal(
                kind="corrected_escalation_procedure",
                business_line="support_outsourcing",
                text=text,
                normalized_key=fingerprint_for(
                    "support_outsourcing", "corrected_escalation_procedure", text
                ),
                reason="corrected SLA from the agent",
            )
        )
    if "email confirmation" in q:
        text = (
            "Finance-sector clients always want email confirmation before a "
            "ticket is closed."
        )
        return SelfEvalResult(
            proposal=MemoryProposal(
                kind="client_preference",
                business_line="support_outsourcing",
                text=text,
                normalized_key=fingerprint_for(
                    "support_outsourcing", "client_preference", text
                ),
                reason="recurring client preference",
            )
        )
    return SelfEvalResult(reason="not_memorable")


def _fake_confirm(message: str, pending: Any, *, client: Any | None = None) -> ProposalDecision:
    low = (message or "").lower().strip()
    if low.startswith("yes"):
        remainder = None
        if "also" in low:
            parts = re.split(r"also", message, maxsplit=1, flags=re.IGNORECASE)
            remainder = parts[1].strip(" .,") if len(parts) > 1 else None
        return ProposalDecision(decision="approve", remainder_question=remainder)
    if low.startswith("no"):
        return ProposalDecision(decision="reject")
    return ProposalDecision(decision="ambiguous")


def _fake_retrieve(question: str, **_: Any) -> list[dict[str, Any]]:
    if "minimum" in (question or "").lower():
        return [
            {
                "source_document": "service-lines",
                "section": "Outsourcing",
                "text": "The minimum customer support outsourcing contract is 6 months.",
                "score": 0.9,
            }
        ]
    return []


def _fake_generate(
    question: str,
    context: list[dict[str, Any]],
    memory_context: list[dict[str, Any]] | None = None,
    **_: Any,
) -> str:
    if memory_context:
        return "Retail payroll tickets now resolve in 24 hours."
    if "minimum" in (question or "").lower():
        return "The minimum support outsourcing contract is 6 months."
    return "I don't have that in the knowledge base."


def _patch() -> None:
    memory_nodes.self_eval.evaluate_memory = _fake_eval
    memory_nodes.confirmation.classify_confirmation = _fake_confirm
    nodes.rag_pipeline.retrieve = _fake_retrieve
    nodes.rag_pipeline.generate_answer = _fake_generate


def _run_turn(conversation: str, question: str) -> Any:
    graph = build_graph(checkpointer=MemorySaver())
    return run_graph(
        graph, question, conversation_id=conversation, user_id=USER_ID
    )


def _record(conversation: str, index: int, result: Any) -> dict[str, Any]:
    name = f"{conversation}-turn{index}"
    write_trace_json(result.trace, OUTPUT_DIR / f"{name}.json")
    return {
        "turn": index,
        "question": result.trace.get("question"),
        "outcome": result.outcome,
        "answer": result.answer,
        "memory_proposal": result.memory_proposal,
        "memory_decision": result.memory_decision,
    }


def _run_conversation(
    conversation: str, questions: list[str]
) -> dict[str, Any]:
    store = get_memory_store()
    turns = [
        _record(conversation, index, _run_turn(conversation, question))
        for index, question in enumerate(questions, start=1)
    ]
    audit = [entry.to_dict() for entry in store.list_audit(conversation)]
    write_trace_json(
        {"conversation_id": conversation, "audit": audit},
        OUTPUT_DIR / f"{conversation}-audit.json",
    )
    return {
        "conversation_id": conversation,
        "turns": turns,
        "facts": [fact.to_mapping() for fact in store.list_facts()],
        "audit": audit,
    }


def _render_markdown(conversations: list[dict[str, Any]]) -> str:
    lines = [
        "# Nexova support agent — memory evidence cycles",
        "",
        "Deterministic capture of the approved and rejected memory cycles (plus an",
        "ambiguous discard). Each turn is a real graph run against the real memory",
        "store; classifiers and RAG are stubbed only to make the capture repeatable",
        "without network access. Raw traces and audit logs sit beside this file.",
        "",
    ]
    for conversation in conversations:
        lines.append(f"## Conversation `{conversation['conversation_id']}`")
        lines.append("")
        for turn in conversation["turns"]:
            lines.append(f"**Turn {turn['turn']} — user:** {turn['question']}")
            lines.append("")
            lines.append(f"- Outcome: `{turn['outcome']}`")
            if turn.get("memory_proposal"):
                proposal = turn["memory_proposal"]
                lines.append(
                    f"- Proposed ({proposal['kind']} / {proposal['business_line']}): "
                    f"{proposal['text']}"
                )
            if turn.get("memory_decision"):
                decision = turn["memory_decision"]
                lines.append(
                    f"- Memory decision: `{decision['decision']}` "
                    f"(applied={decision.get('applied')})"
                )
            lines.append(f"- Assistant: {turn['answer']}")
            lines.append("")
        decisions = [entry["decision"] for entry in conversation["audit"]]
        lines.append(f"Audit decisions: {decisions}")
        lines.append("")

    lines.extend(
        [
            "## What this proves",
            "",
            "1. A correction is proposed in-conversation and is not written yet.",
            "2. An explicit approval writes and audits it; a later turn answers from it.",
            "3. A rejection leaves approved memory unchanged and is still audited.",
            "4. An ambiguous reply is discarded by default, never treated as approval.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    reset_memory_store()
    _patch()

    approved = _run_conversation(
        "cycle-approved",
        [
            "Actually payroll resolution for retail clients now takes 24 hours, not 48.",
            "Yes, remember that. Also, what is the minimum support contract?",
            "How long does payroll resolution take for retail clients now?",
        ],
    )
    rejected = _run_conversation(
        "cycle-rejected",
        [
            "The finance client always wants email confirmation before closing.",
            "No, don't remember that.",
            "What does the finance client prefer when wrapping up?",
        ],
    )
    ambiguous = _run_conversation(
        "cycle-ambiguous",
        [
            "The finance client always wants email confirmation before closing.",
            "Hmm, not sure right now.",
        ],
    )

    conversations = [approved, rejected, ambiguous]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "cycles.json").write_text(
        json.dumps({"conversations": conversations}, indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    (OUTPUT_DIR / "cycles.md").write_text(
        _render_markdown(conversations), encoding="utf-8"
    )

    print(f"Wrote memory evidence to {OUTPUT_DIR}")
    for conversation in conversations:
        print(f"  {conversation['conversation_id']}: "
              f"{[turn['outcome'] for turn in conversation['turns']]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
