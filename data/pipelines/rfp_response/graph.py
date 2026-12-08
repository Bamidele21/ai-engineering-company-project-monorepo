"""Dedicated ``nexova_rfp_response`` graph.

Parent graph: prepare -> one section subgraph per department (Send) -> collect.
Section graph: generate -> three parallel evaluators -> aggregate -> retry/done.
The pipeline is DB-free; the backend injects a progress callback and owns all
persistence and ticket status transitions.
"""

from __future__ import annotations

import time
from functools import wraps
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from data.pipelines.rfp_intake.departments import (
    DEPARTMENT_IDS,
    department_name,
    department_owner,
)
from data.pipelines.rfp_intake.graph import validate_topology
from data.pipelines.rfp_intake.llm import get_llm
from data.pipelines.rfp_response import settings
from data.pipelines.rfp_response.evaluators import (
    compose_evaluation,
    evaluate_compliance_section,
    evaluate_readability,
    evaluate_relevance,
)
from data.pipelines.rfp_response.generators import generate_section
from data.pipelines.rfp_response.knowledge import retrieve_references
from data.pipelines.rfp_response.progress import (
    EVENT_EVALUATION_STARTED,
    EVENT_RESPONSE_COMPLETED,
    EVENT_RESPONSE_STARTED,
    EVENT_SECTION_DRAFTED,
    EVENT_SECTION_EVALUATED,
    EVENT_SECTION_RETRY,
    ProgressCallback,
    emit,
)
from data.pipelines.rfp_response.state import (
    RESPONSE_STATE_KEYS,
    SECTION_STATE_KEYS,
    ResponseState,
    SectionState,
    StateContractError,
    validate_state_update,
)

GRAPH_NAME = "nexova_rfp_response"
SECTION_GRAPH_NAME = "nexova_rfp_response_section"

SECTION_NODE_NAMES: tuple[str, ...] = (
    "start",
    "generate",
    "evaluate_readability",
    "evaluate_relevance",
    "evaluate_compliance",
    "aggregate",
    "finalize",
)

SECTION_STATIC_EDGES: dict[str, tuple[str, ...]] = {
    START: ("start",),
    "start": ("generate",),
    "evaluate_readability": ("aggregate",),
    "evaluate_relevance": ("aggregate",),
    "evaluate_compliance": ("aggregate",),
    "finalize": (END,),
}

SECTION_CONDITIONAL_TARGETS: dict[str, dict[str, str]] = {
    "generate": {
        "readability": "evaluate_readability",
        "relevance": "evaluate_relevance",
        "compliance": "evaluate_compliance",
    },
    "aggregate": {"retry": "generate", "done": "finalize"},
}

PARENT_NODE_NAMES: tuple[str, ...] = ("prepare", "section_workflow", "collect")

PARENT_STATIC_EDGES: dict[str, tuple[str, ...]] = {
    START: ("prepare",),
    "section_workflow": ("collect",),
    "collect": (END,),
}

PARENT_CONDITIONAL_TARGETS: dict[str, dict[str, str]] = {
    "prepare": {"sections": "section_workflow", "collect": "collect"}
}


class ResponseInputError(ValueError):
    """The Part 1 handoff or one of its departments is unusable."""


class ResponseResultError(ValueError):
    """The graph finished but its result violates the Part 2 contract."""


class ResponseDeadlineExceeded(RuntimeError):
    """The response pipeline exceeded its wall-clock budget."""


def _check_deadline(state: dict[str, Any]) -> None:
    deadline = state.get("deadline_at")
    if deadline is not None and time.monotonic() > float(deadline):
        raise ResponseDeadlineExceeded(
            "RFP response generation exceeded its wall-clock deadline"
        )


def _checked(
    node_name: str,
    fn: Callable[[dict[str, Any]], dict[str, Any]],
    state_keys: frozenset[str],
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    @wraps(fn)
    def wrapper(state: dict[str, Any]) -> dict[str, Any]:
        update = fn(state)
        validate_state_update(node_name, update, state_keys)
        return update

    return wrapper


# ---------------------------------------------------------------------------
# Section subgraph
# ---------------------------------------------------------------------------


def start_section(state: SectionState) -> dict[str, Any]:
    department = dict(state.get("department") or {})
    department_id = str(department.get("department_id") or "").strip().lower()
    if department_id not in DEPARTMENT_IDS:
        raise ResponseInputError(f"Unknown department id: {department_id}")
    return {"attempt": 0, "outcome": "started"}


def generate_section_node(
    llm: Any, progress: ProgressCallback | None
) -> Callable[[SectionState], dict[str, Any]]:
    def node(state: SectionState) -> dict[str, Any]:
        _check_deadline(state)
        attempt = int(state.get("attempt") or 0) + 1
        department = dict(state.get("department") or {})
        department_id = str(department.get("department_id") or "").strip().lower()
        draft = generate_section(
            department_id,
            dict(state.get("metadata") or {}),
            department,
            llm=llm,
            attempt=attempt,
            previous_draft=state.get("prior_draft"),
            feedback=state.get("feedback"),
            knowledge=list(state.get("knowledge") or []),
        )
        emit(
            progress,
            {
                "type": EVENT_SECTION_DRAFTED,
                "ticket_id": state.get("ticket_id", ""),
                "department_id": department_id,
                "attempt": attempt,
                "content_markdown": draft["content_markdown"],
                "open_questions": list(draft["open_questions"]),
            },
        )
        return {
            "attempt": attempt,
            "draft": draft["content_markdown"],
            "section_text": draft["content_markdown"],
            "open_questions": list(draft["open_questions"]),
            "outcome": "generated",
        }

    return node


def make_fan_out_evaluators(
    progress: ProgressCallback | None,
) -> Callable[[SectionState], list[Send]]:
    def fan_out_evaluators(state: SectionState) -> list[Send]:
        department = dict(state.get("department") or {})
        department_id = str(department.get("department_id") or "").strip().lower()
        attempt = int(state.get("attempt") or 1)
        emit(
            progress,
            {
                "type": EVENT_EVALUATION_STARTED,
                "ticket_id": state.get("ticket_id", ""),
                "department_id": department_id,
                "attempt": attempt,
            },
        )
        payload = {
            "ticket_id": state.get("ticket_id", ""),
            "department": department,
            "metadata": dict(state.get("metadata") or {}),
            "language": state.get("language"),
            "attempt": attempt,
            "section_text": str(state.get("section_text") or ""),
            "deadline_at": state.get("deadline_at"),
        }
        return [
            Send("evaluate_readability", payload),
            Send("evaluate_relevance", payload),
            Send("evaluate_compliance", payload),
        ]

    return fan_out_evaluators


def evaluate_readability_node(state: SectionState) -> dict[str, Any]:
    result = evaluate_readability(
        str(state.get("section_text") or ""), language=state.get("language")
    )
    return {"readability": {**result, "attempt": int(state.get("attempt") or 1)}}


def evaluate_relevance_node(llm: Any) -> Callable[[SectionState], dict[str, Any]]:
    def node(state: SectionState) -> dict[str, Any]:
        _check_deadline(state)
        department = dict(state.get("department") or {})
        result = evaluate_relevance(
            str(state.get("section_text") or ""),
            department_id=str(department.get("department_id") or "").strip().lower(),
            metadata=dict(state.get("metadata") or {}),
            department=department,
            llm=llm,
        )
        return {"relevance": {**result, "attempt": int(state.get("attempt") or 1)}}

    return node


def evaluate_compliance_node(state: SectionState) -> dict[str, Any]:
    department = dict(state.get("department") or {})
    result = evaluate_compliance_section(
        str(state.get("section_text") or ""),
        department_id=str(department.get("department_id") or "").strip().lower(),
        metadata=dict(state.get("metadata") or {}),
        department=department,
    )
    return {"compliance": {**result, "attempt": int(state.get("attempt") or 1)}}


def aggregate_evaluation(
    progress: ProgressCallback | None,
) -> Callable[[SectionState], dict[str, Any]]:
    def node(state: SectionState) -> dict[str, Any]:
        attempt = int(state.get("attempt") or 1)
        max_attempts = int(state.get("max_attempts") or settings.max_attempts())
        readability = dict(state.get("readability") or {})
        relevance = dict(state.get("relevance") or {})
        compliance = dict(state.get("compliance") or {})
        for name, result in (
            ("readability", readability),
            ("relevance", relevance),
            ("compliance", compliance),
        ):
            if int(result.get("attempt") or -1) != attempt:
                raise StateContractError(
                    f"Stale {name} evaluation: expected attempt {attempt}, "
                    f"got {result.get('attempt')}"
                )

        department = dict(state.get("department") or {})
        evaluation = compose_evaluation(
            ticket_id=str(state.get("ticket_id") or ""),
            department_id=str(department.get("department_id") or "").strip().lower(),
            attempt=attempt,
            max_attempts=max_attempts,
            draft=str(state.get("draft") or ""),
            readability=readability,
            relevance=relevance,
            compliance=compliance,
            language=state.get("language"),
        )

        if evaluation["overall_pass"]:
            outcome = "done"
        elif evaluation.get("evaluator_error"):
            outcome = "done"
        elif attempt >= max_attempts:
            outcome = "done"
        else:
            outcome = "retry"

        emit(
            progress,
            {
                "type": EVENT_SECTION_EVALUATED,
                "ticket_id": state.get("ticket_id", ""),
                "department_id": department.get("department_id"),
                "attempt": attempt,
                "evaluation_result": evaluation,
                "review_status": evaluation.get("review_status"),
                "open_questions": list(state.get("open_questions") or []),
                "reference_sources": list(state.get("knowledge_sources") or []),
            },
        )

        update: dict[str, Any] = {
            "evaluation": evaluation,
            "history": [evaluation],
            "outcome": outcome,
        }
        if outcome == "retry":
            update["prior_draft"] = str(state.get("draft") or "")
            update["feedback"] = str(evaluation.get("feedback_for_generator") or "")
            emit(
                progress,
                {
                    "type": EVENT_SECTION_RETRY,
                    "ticket_id": state.get("ticket_id", ""),
                    "department_id": department.get("department_id"),
                    "attempt": attempt + 1,
                    "feedback": update["feedback"],
                },
            )
        return update

    return node


def route_after_aggregate(state: SectionState) -> str:
    return "retry" if state.get("outcome") == "retry" else "done"


def finalize_section(state: SectionState) -> dict[str, Any]:
    department = dict(state.get("department") or {})
    department_id = str(department.get("department_id") or "").strip().lower()
    evaluation = dict(state.get("evaluation") or {})
    review_status = str(evaluation.get("review_status") or "needs_human_review")
    if not evaluation or not evaluation.get("overall_pass"):
        if review_status != "needs_human_review":
            review_status = "needs_human_review"
    compliance = evaluation.get("compliance") or {}
    result = {
        "department_id": department_id,
        "department_name": department_name(department_id),
        "owner": str(department.get("owner") or department_owner(department_id)),
        "draft_content": str(state.get("draft") or ""),
        "open_questions": list(state.get("open_questions") or []),
        "evaluation_result": evaluation,
        "evaluation_history": list(state.get("history") or []),
        "iterations": int(state.get("attempt") or 1),
        "review_status": review_status,
        "reference_sources": list(state.get("knowledge_sources") or []),
        "commitments": dict(compliance.get("commitments") or {}),
    }
    return {"result": result, "outcome": "finalized"}


def _make_section_nodes(
    llm: Any, progress: ProgressCallback | None
) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
    return {
        "start": start_section,
        "generate": generate_section_node(llm, progress),
        "evaluate_readability": evaluate_readability_node,
        "evaluate_relevance": evaluate_relevance_node(llm),
        "evaluate_compliance": evaluate_compliance_node,
        "aggregate": aggregate_evaluation(progress),
        "finalize": finalize_section,
    }


def build_section_graph(
    llm: Any, progress: ProgressCallback | None = None
) -> Any:
    validate_topology(
        SECTION_NODE_NAMES, SECTION_CONDITIONAL_TARGETS, SECTION_STATIC_EDGES
    )
    nodes = _make_section_nodes(llm, progress)

    builder = StateGraph(SectionState)
    for name in SECTION_NODE_NAMES:
        builder.add_node(
            name, _checked(name, nodes[name], SECTION_STATE_KEYS)
        )

    builder.add_edge(START, "start")
    builder.add_edge("start", "generate")
    builder.add_conditional_edges(
        "generate",
        make_fan_out_evaluators(progress),
        SECTION_CONDITIONAL_TARGETS["generate"],
    )
    builder.add_edge("evaluate_readability", "aggregate")
    builder.add_edge("evaluate_relevance", "aggregate")
    builder.add_edge("evaluate_compliance", "aggregate")
    builder.add_conditional_edges(
        "aggregate",
        route_after_aggregate,
        SECTION_CONDITIONAL_TARGETS["aggregate"],
    )
    builder.add_edge("finalize", END)
    return builder.compile(name=SECTION_GRAPH_NAME)


# ---------------------------------------------------------------------------
# Parent graph
# ---------------------------------------------------------------------------


def prepare_response(
    retrieve_fn: Any, progress: ProgressCallback | None
) -> Callable[[ResponseState], dict[str, Any]]:
    def node(state: ResponseState) -> dict[str, Any]:
        handoff = dict(state.get("handoff") or {})
        metadata = dict(handoff.get("metadata") or {})
        if not metadata:
            raise ResponseInputError("The Part 1 handoff has no metadata")
        ticket_id = str(handoff.get("ticket_id") or state.get("ticket_id") or "")
        entries = list(handoff.get("departments") or [])

        payloads: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ResponseInputError("The Part 1 handoff has a malformed department entry")
            department_id = str(entry.get("department_id") or "").strip().lower()
            if department_id not in DEPARTMENT_IDS:
                raise ResponseInputError(f"Unknown department id: {department_id}")
            if department_id in seen:
                raise ResponseInputError(
                    f"Duplicate department in the Part 1 handoff: {department_id}"
                )
            seen.add(department_id)
            snippets, sources = retrieve_references(
                department_id, metadata, retrieve_fn=retrieve_fn
            )
            payloads.append(
                {
                    "ticket_id": ticket_id,
                    "metadata": metadata,
                    "department": {
                        "department_id": department_id,
                        "department_name": department_name(department_id),
                        "owner": str(
                            entry.get("owner") or department_owner(department_id)
                        ),
                        "key_aspects": dict(entry.get("key_aspects") or {}),
                        "open_questions": list(entry.get("open_questions") or []),
                    },
                    "language": metadata.get("language"),
                    "max_attempts": int(
                        state.get("max_attempts") or settings.max_attempts()
                    ),
                    "deadline_at": state.get("deadline_at"),
                    "knowledge": snippets,
                    "knowledge_sources": sources,
                }
            )

        emit(
            progress,
            {
                "type": EVENT_RESPONSE_STARTED,
                "ticket_id": ticket_id,
                "department_ids": [
                    payload["department"]["department_id"] for payload in payloads
                ],
            },
        )
        return {"departments": payloads, "outcome": "prepared"}

    return node


def fan_out_sections(state: ResponseState) -> str | list[Send]:
    payloads = list(state.get("departments") or [])
    if not payloads:
        return "collect"
    return [Send("section_workflow", payload) for payload in payloads]


def make_section_workflow(section_graph: Any) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def section_workflow(state: dict[str, Any]) -> dict[str, Any]:
        max_attempts = int(state.get("max_attempts") or settings.max_attempts())
        result = section_graph.invoke(
            dict(state),
            config={
                "recursion_limit": 10 + 6 * max_attempts,
                "max_concurrency": settings.max_concurrency(),
            },
        )
        section = dict(result.get("result") or {})
        department_id = str(section.get("department_id") or "").strip().lower()
        if not department_id:
            raise ResponseResultError(
                f"Section workflow returned no department id: {result}"
            )
        return {"sections": {department_id: section}}

    return section_workflow


def make_collect_sections(
    progress: ProgressCallback | None,
) -> Callable[[ResponseState], dict[str, Any]]:
    def collect_sections(state: ResponseState) -> dict[str, Any]:
        payloads = list(state.get("departments") or [])
        expected = [
            str(payload.get("department", {}).get("department_id") or "").strip().lower()
            for payload in payloads
        ]
        sections = dict(state.get("sections") or {})
        if set(sections) != set(expected):
            raise ResponseResultError(
                "Department sections do not match the active handoff departments: "
                f"expected {sorted(expected)}, got {sorted(sections)}"
            )

        ordered = [
            sections[department_id]
            for department_id in DEPARTMENT_IDS
            if department_id in sections
        ]
        needs_review = any(
            section.get("review_status") == "needs_human_review"
            or not section.get("evaluation_result")
            for section in ordered
        )
        if not ordered:
            needs_review = True

        iterations = [int(section.get("iterations") or 0) for section in ordered]
        summary = {
            "departments": len(ordered),
            "passed": sum(
                1 for section in ordered if section.get("review_status") == "passed"
            ),
            "needs_human_review": sum(
                1
                for section in ordered
                if section.get("review_status") == "needs_human_review"
            ),
            "iterations_total": sum(iterations),
            "iterations_average": (
                round(sum(iterations) / len(iterations), 2) if iterations else 0.0
            ),
        }
        result = {
            "ticket_id": state.get("ticket_id", ""),
            "rfp_id": state.get("rfp_id", ""),
            "sections": ordered,
            "ticket_needs_human_review": needs_review,
            "all_sections_passed": bool(ordered) and not needs_review,
            "summary": summary,
        }
        emit(
            progress,
            {
                "type": EVENT_RESPONSE_COMPLETED,
                "ticket_id": result["ticket_id"],
                "ticket_needs_human_review": needs_review,
                "summary": summary,
            },
        )
        return {"result": result, "outcome": "collected"}

    return collect_sections


def build_graph(
    llm: Any | None = None,
    progress: ProgressCallback | None = None,
    retrieve_fn: Any | None = None,
) -> Any:
    """Build and compile the DB-free response graph (no checkpointer)."""

    resolved_llm = llm if llm is not None else get_llm()
    validate_topology(
        PARENT_NODE_NAMES, PARENT_CONDITIONAL_TARGETS, PARENT_STATIC_EDGES
    )
    section_graph = build_section_graph(resolved_llm, progress)
    nodes = {
        "prepare": prepare_response(retrieve_fn, progress),
        "section_workflow": make_section_workflow(section_graph),
        "collect": make_collect_sections(progress),
    }

    builder = StateGraph(ResponseState)
    for name in PARENT_NODE_NAMES:
        builder.add_node(name, _checked(name, nodes[name], RESPONSE_STATE_KEYS))

    builder.add_edge(START, "prepare")
    builder.add_conditional_edges(
        "prepare", fan_out_sections, PARENT_CONDITIONAL_TARGETS["prepare"]
    )
    builder.add_edge("section_workflow", "collect")
    builder.add_edge("collect", END)
    return builder.compile(name=GRAPH_NAME)


__all__ = [
    "GRAPH_NAME",
    "PARENT_CONDITIONAL_TARGETS",
    "PARENT_NODE_NAMES",
    "PARENT_STATIC_EDGES",
    "ResponseDeadlineExceeded",
    "ResponseInputError",
    "ResponseResultError",
    "SECTION_CONDITIONAL_TARGETS",
    "SECTION_GRAPH_NAME",
    "SECTION_NODE_NAMES",
    "SECTION_STATIC_EDGES",
    "build_graph",
    "build_section_graph",
]
