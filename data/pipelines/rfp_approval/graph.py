"""Dedicated ``nexova_rfp_approval`` graph (Milestone 9, Part 3).

Parent graph: prepare -> one department subgraph per active department via
``Send`` -> finalize_document -> END.

Branch subgraph: arbitrate -> await_approval (``interrupt``) / revise_section /
record_needs_review. Each branch has its own typed state, so a pause on one
department's approval cannot corrupt or block another branch's state.

The graph is persistence- and transport-free: the backend runner opens the
durable checkpointer, invokes/resumes it, and persists tasks/trace/final
document. The only external services used are the injected LLM and the
deterministic evaluators.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from data.pipelines.rfp_intake.departments import (
    DEPARTMENT_IDS,
    department_name,
    department_owner,
)
from data.pipelines.rfp_intake.graph import validate_topology
from data.pipelines.rfp_intake.llm import get_llm
from data.pipelines.rfp_response.evaluators import (
    compose_evaluation,
    evaluate_compliance_section,
    evaluate_readability,
    evaluate_relevance,
)
from data.pipelines.rfp_response.generators import generate_section
from data.pipelines.rfp_response.models import draft_sha256
from data.pipelines.rfp_response.state import StateContractError
from data.pipelines.rfp_approval import settings
from data.pipelines.rfp_approval.arbitration import (
    arbitration_summary,
    conflicts_for_department,
    detect_conflicts,
    escalation_outcome,
)
from data.pipelines.rfp_approval.decisions import (
    ACTION_APPROVE,
    DecisionError,
    next_step,
    normalize_decision,
)
from data.pipelines.rfp_approval.final_document import (
    FinalDocumentError,
    build_final_document,
)
from data.pipelines.rfp_approval.progress import (
    EVENT_APPROVAL_COMPLETED,
    EVENT_APPROVAL_FAILED,
    EVENT_APPROVAL_STARTED,
    EVENT_ARBITRATION_COMPLETED,
    EVENT_DECISION_RECEIVED,
    EVENT_FINAL_DOCUMENT_GENERATED,
    EVENT_SECTION_REVISED,
    ProgressCallback,
    emit,
)
from data.pipelines.rfp_approval.state import (
    APPROVAL_STATE_KEYS,
    BRANCH_STATE_KEYS,
    OUTCOME_APPROVED,
    OUTCOME_AWAITING_APPROVAL,
    OUTCOME_COMPLETED,
    OUTCOME_NEEDS_REVIEW,
    OUTCOME_NO_DEPARTMENTS,
    OUTCOME_PREPARED,
    OUTCOME_REJECTED,
    OUTCOME_REVISION_REQUIRED,
    OUTCOME_REVISED,
    ApprovalState,
    BranchState,
    trace_event,
    validate_approval_update,
    validate_branch_update,
)

GRAPH_NAME = "nexova_rfp_approval"
BRANCH_GRAPH_NAME = "nexova_rfp_approval_branch"

RESPONSE_HANDOFF_SCHEMA = "rfp_response.handoff.v1"

BRANCH_NODE_NAMES: tuple[str, ...] = (
    "arbitrate",
    "await_approval",
    "revise_section",
    "record_approved",
    "record_needs_review",
)
BRANCH_STATIC_EDGES: dict[str, tuple[str, ...]] = {
    START: ("arbitrate",),
    "record_approved": (END,),
    "record_needs_review": (END,),
}
BRANCH_CONDITIONAL_TARGETS: dict[str, dict[str, str]] = {
    "arbitrate": {
        "clear": "await_approval",
        "revise": "revise_section",
        "needs_review": "record_needs_review",
    },
    "await_approval": {
        "approved": "record_approved",
        "revise": "revise_section",
        "needs_review": "record_needs_review",
    },
    "revise_section": {
        "revised": "arbitrate",
        "needs_review": "record_needs_review",
    },
}

PARENT_NODE_NAMES: tuple[str, ...] = (
    "prepare",
    "department_branch",
    "finalize_document",
)
PARENT_STATIC_EDGES: dict[str, tuple[str, ...]] = {
    START: ("prepare",),
    "department_branch": ("finalize_document",),
    "finalize_document": (END,),
}
PARENT_CONDITIONAL_TARGETS: dict[str, dict[str, str]] = {
    "prepare": {"branches": "department_branch", "finalize": "finalize_document"}
}


class ApprovalInputError(ValueError):
    """The Part 2 handoff is not usable for Part 3."""


class ApprovalResultError(ValueError):
    """The approval graph finished with an invalid result contract."""


class ApprovalDeadlineExceeded(RuntimeError):
    """The approval run exceeded its wall-clock budget."""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _check_deadline(state: dict[str, Any]) -> None:
    deadline = state.get("deadline_at")
    if deadline is not None and time.monotonic() > float(deadline):
        raise ApprovalDeadlineExceeded(
            "RFP approval exceeded its wall-clock deadline"
        )


def _check_branch(
    node_name: str, fn: Callable[[BranchState], dict[str, Any]]
) -> Callable[[BranchState], dict[str, Any]]:
    @wraps(fn)
    def wrapper(state: BranchState) -> dict[str, Any]:
        update = fn(state)
        validate_branch_update(node_name, update)
        return update

    return wrapper


def _check_parent(
    node_name: str, fn: Callable[[ApprovalState], dict[str, Any]]
) -> Callable[[ApprovalState], dict[str, Any]]:
    @wraps(fn)
    def wrapper(state: ApprovalState) -> dict[str, Any]:
        update = fn(state)
        validate_approval_update(node_name, update)
        return update

    return wrapper


def _department_id(state: dict[str, Any]) -> str:
    department = dict(state.get("department") or {})
    value = str(department.get("department_id") or "").strip().lower()
    if value not in DEPARTMENT_IDS:
        raise ApprovalInputError(f"Unknown department id: {value}")
    return value


def _sections_with_current(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Overlay the branch's current draft onto the frozen section snapshot."""

    department_id = _department_id(state)
    current = {
        "department_id": department_id,
        "draft_content": str(state.get("draft_content") or ""),
        "evaluation_result": dict(state.get("evaluation_result") or {}),
        "commitments": dict(state.get("commitments") or {}),
        "key_aspects": dict((state.get("department") or {}).get("key_aspects") or {}),
        "open_questions": list((state.get("department") or {}).get("open_questions") or []),
    }
    sections: list[dict[str, Any]] = []
    replaced = False
    for entry in state.get("all_sections") or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("department_id") or "").strip().lower() == department_id:
            sections.append({**entry, **current})
            replaced = True
        else:
            sections.append(dict(entry))
    if not replaced:
        sections.append(current)
    return sections


# ---------------------------------------------------------------------------
# Branch subgraph
# ---------------------------------------------------------------------------


def arbitrate_branch(state: BranchState) -> dict[str, Any]:
    """Detect BRIEFING conflicts for this department and decide the next step."""

    _check_deadline(state)
    department_id = _department_id(state)
    metadata = dict(state.get("metadata") or {})
    revision_round = max(0, int(state.get("revision_round") or 0))
    max_iterations = max(
        1, int(state.get("max_iterations") or settings.max_iterations())
    )
    sections = _sections_with_current(state)
    all_conflicts = detect_conflicts(sections, metadata)
    conflicts = conflicts_for_department(all_conflicts, department_id)
    summary = arbitration_summary(all_conflicts)
    draft = str(state.get("draft_content") or "")
    event = trace_event(
        event_id=f"{state.get('ticket_id')}:{department_id}:arbitrate:{revision_round}",
        node="arbitrate",
        agent="deterministic-arbiter",
        department_id=department_id,
        revision=revision_round,
        input_summary={
            "draft_sha256": draft_sha256(draft) if draft else "",
            "revision_round": revision_round,
        },
        output_summary=summary,
    )

    if not conflicts:
        return {
            "arbitration": [],
            "feedback": "",
            "outcome": "clear",
            "trace": [event],
        }

    feedback = "\n".join(
        str(item.get("feedback") or "") for item in conflicts if item.get("feedback")
    )
    if revision_round < max_iterations:
        return {
            "arbitration": conflicts,
            "feedback": feedback,
            "outcome": "revision_required",
            "trace": [event],
        }

    outcome = escalation_outcome(all_conflicts, department_id)
    return {
        "arbitration": conflicts,
        "feedback": feedback,
        "error": (
            f"Arbitration unresolved after {max_iterations} revision round(s): "
            + ", ".join(str(item.get("trigger_id")) for item in conflicts)
        ),
        "outcome": outcome if outcome in {OUTCOME_REJECTED, OUTCOME_NEEDS_REVIEW} else OUTCOME_NEEDS_REVIEW,
        "trace": [event],
    }


def route_after_arbitrate(state: BranchState) -> str:
    outcome = str(state.get("outcome") or "")
    if outcome == "clear":
        return "clear"
    if outcome == OUTCOME_REVISION_REQUIRED:
        return "revise"
    return "needs_review"


def _approval_payload(state: BranchState) -> dict[str, Any]:
    department_id = _department_id(state)
    department = dict(state.get("department") or {})
    draft = str(state.get("draft_content") or department.get("draft_content") or "")
    evaluation = dict(
        state.get("evaluation_result") or department.get("evaluation_result") or {}
    )
    arbitration = list(state.get("arbitration") or [])
    return {
        "type": "department_approval",
        "ticket_id": str(state.get("ticket_id") or ""),
        "rfp_id": str(state.get("rfp_id") or ""),
        "department_id": department_id,
        "department_name": department_name(department_id),
        "owner": str(department.get("owner") or department_owner(department_id)),
        "revision_round": int(state.get("revision_round") or 0),
        "max_iterations": int(
            state.get("max_iterations") or settings.max_iterations()
        ),
        "draft_content": draft,
        "draft_sha256": draft_sha256(draft),
        "evaluation_result": evaluation,
        "commitments": dict(
            state.get("commitments") or department.get("commitments") or {}
        ),
        "review_status": str(
            evaluation.get("review_status") or department.get("review_status") or ""
        ),
        "open_questions": list(department.get("open_questions") or []),
        "arbitration": arbitration,
        "arbitration_required": bool(arbitration),
        "prior_feedback": str(state.get("feedback") or ""),
        "trace": list(state.get("trace") or []),
        "instructions": (
            "Review the draft and the arbitration findings. Approve, reject with "
            "feedback, or request changes with concrete feedback."
        ),
    }


def await_approval(state: BranchState) -> dict[str, Any]:
    """Pause for the department owner. ``interrupt`` must be the first effect."""

    payload = _approval_payload(state)
    raw = interrupt(payload)
    decision = normalize_decision(raw)
    department_id = _department_id(state)
    revision_round = int(state.get("revision_round") or 0)
    action = str(decision.get("action") or "")
    event = trace_event(
        event_id=(
            f"{state.get('ticket_id')}:{department_id}:decision:"
            f"{revision_round}:{action}"
        ),
        node="await_approval",
        agent="human-approver",
        department_id=department_id,
        revision=revision_round,
        input_summary={
            "draft_sha256": draft_sha256(str(state.get("draft_content") or "")),
            "approver": decision.get("approver") or "",
        },
        output_summary={
            "action": action,
            "feedback_chars": len(str(decision.get("feedback") or "")),
        },
    )
    emit(
        None,
        {
            "type": EVENT_DECISION_RECEIVED,
            "ticket_id": state.get("ticket_id", ""),
            "department_id": department_id,
            "revision_round": revision_round,
            "action": action,
        },
    )
    return {
        "decision": decision,
        "feedback": str(decision.get("feedback") or ""),
        "outcome": "decided",
        "trace": [event],
    }


def route_after_await(state: BranchState) -> str:
    decision = dict(state.get("decision") or {})
    action = str(decision.get("action") or "")
    if action == ACTION_APPROVE:
        return "approved"
    step = next_step(
        action,
        int(state.get("revision_round") or 0),
        int(state.get("max_iterations") or settings.max_iterations()),
    )
    return "revise" if step == "revise" else "needs_review"


def revise_section(state: BranchState, *, llm: Any) -> dict[str, Any]:
    """Regenerate one section with human/arbitration feedback and re-evaluate."""

    _check_deadline(state)
    department_id = _department_id(state)
    metadata = dict(state.get("metadata") or {})
    department = dict(state.get("department") or {})
    revision_round = int(state.get("revision_round") or 0) + 1
    max_iterations = max(
        1, int(state.get("max_iterations") or settings.max_iterations())
    )
    prior_draft = str(
        state.get("draft_content") or department.get("draft_content") or ""
    )
    feedback = str(state.get("feedback") or "").strip() or (
        "Revise the section to satisfy the reviewer and the company guidelines."
    )
    attempt = max(1, revision_round)
    try:
        draft = generate_section(
            department_id,
            metadata,
            department,
            llm=llm,
            attempt=attempt,
            previous_draft=prior_draft or None,
            feedback=feedback,
            knowledge=list(state.get("knowledge") or []),
        )
        text = draft["content_markdown"]
        readability = evaluate_readability(text, language=state.get("language"))
        relevance = evaluate_relevance(
            text,
            department_id=department_id,
            metadata=metadata,
            department=department,
            llm=llm,
        )
        compliance = evaluate_compliance_section(
            text,
            department_id=department_id,
            metadata=metadata,
            department=department,
        )
        evaluation = compose_evaluation(
            ticket_id=str(state.get("ticket_id") or ""),
            department_id=department_id,
            attempt=attempt,
            max_attempts=attempt,
            draft=text,
            readability=readability,
            relevance=relevance,
            compliance=compliance,
            language=state.get("language"),
        )
    except Exception as error:  # noqa: BLE001 - the branch must terminate honestly
        event = trace_event(
            event_id=(
                f"{state.get('ticket_id')}:{department_id}:revision_failed:"
                f"{revision_round}"
            ),
            node="revise_section",
            agent=f"generator:{department_id}",
            department_id=department_id,
            revision=revision_round,
            input_summary={
                "prior_draft_sha256": draft_sha256(prior_draft) if prior_draft else "",
                "feedback_chars": len(feedback),
            },
            output_summary={"error": f"{type(error).__name__}: {error}"[:500]},
            status="error",
        )
        return {
            "revision_round": revision_round,
            "error": f"{type(error).__name__}: {error}"[:500],
            "outcome": "revision_failed",
            "trace": [event],
        }

    event = trace_event(
        event_id=f"{state.get('ticket_id')}:{department_id}:revision:{revision_round}",
        node="revise_section",
        agent=f"generator:{department_id}",
        department_id=department_id,
        revision=revision_round,
        input_summary={
            "prior_draft_sha256": draft_sha256(prior_draft) if prior_draft else "",
            "feedback_chars": len(feedback),
        },
        output_summary={
            "draft_sha256": draft_sha256(text),
            "overall_pass": bool(evaluation.get("overall_pass")),
            "review_status": evaluation.get("review_status"),
        },
    )
    emit(
        None,
        {
            "type": EVENT_SECTION_REVISED,
            "ticket_id": state.get("ticket_id", ""),
            "department_id": department_id,
            "revision_round": revision_round,
            "draft_content": text,
            "evaluation_result": evaluation,
            "commitments": dict(compliance.get("commitments") or {}),
            "open_questions": list(draft.get("open_questions") or []),
        },
    )
    return {
        "revision_round": revision_round,
        "draft_content": text,
        "evaluation_result": evaluation,
        "commitments": dict(compliance.get("commitments") or {}),
        "outcome": OUTCOME_REVISED,
        "trace": [event],
    }


def route_after_revise(state: BranchState) -> str:
    return "revised" if state.get("outcome") == OUTCOME_REVISED else "needs_review"


def _branch_result(state: BranchState, *, approval_status: str) -> dict[str, Any]:
    department_id = _department_id(state)
    department = dict(state.get("department") or {})
    decision = dict(state.get("decision") or {})
    draft = str(state.get("draft_content") or department.get("draft_content") or "")
    evaluation = dict(
        state.get("evaluation_result") or department.get("evaluation_result") or {}
    )
    arbitration = list(state.get("arbitration") or [])
    arbiter = ""
    triggers: list[str] = []
    for conflict in arbitration:
        if isinstance(conflict, dict):
            triggers.append(str(conflict.get("trigger_id") or ""))
            arbiter = arbiter or str(conflict.get("arbiter") or "")
    return {
        "department_id": department_id,
        "department_name": department_name(department_id),
        "owner": str(department.get("owner") or department_owner(department_id)),
        "section_row_id": department.get("section_row_id"),
        "draft_content": draft,
        "draft_sha256": draft_sha256(draft),
        "evaluation_result": evaluation,
        "commitments": dict(
            state.get("commitments") or department.get("commitments") or {}
        ),
        "review_status": str(
            evaluation.get("review_status") or department.get("review_status") or ""
        ),
        "approval_status": approval_status,
        "approver": str(
            decision.get("approver")
            or decision.get("approver_name")
            or department.get("owner")
            or department_owner(department_id)
        ),
        "approver_email": str(decision.get("approver_email") or ""),
        "approved_at": (
            str(decision.get("decided_at") or _utcnow())
            if approval_status == OUTCOME_APPROVED
            else ""
        ),
        "decision": decision,
        "arbitration": arbitration,
        "trigger_ids": [value for value in triggers if value],
        "arbiter": arbiter,
        "open_questions": list(department.get("open_questions") or []),
        "key_aspects": dict(department.get("key_aspects") or {}),
        "revision_round": int(state.get("revision_round") or 0),
        "outcome": approval_status,
        "error": str(state.get("error") or ""),
    }


def record_approved(state: BranchState) -> dict[str, Any]:
    department_id = _department_id(state)
    result = _branch_result(state, approval_status=OUTCOME_APPROVED)
    event = trace_event(
        event_id=f"{state.get('ticket_id')}:{department_id}:approved:{result['revision_round']}",
        node="record_approved",
        agent="approval-recorder",
        department_id=department_id,
        revision=result["revision_round"],
        input_summary={"approver": result["approver"]},
        output_summary={"approval_status": OUTCOME_APPROVED},
    )
    emit(
        None,
        {
            "type": EVENT_APPROVAL_COMPLETED,
            "ticket_id": state.get("ticket_id", ""),
            "department_id": department_id,
            "approval_status": OUTCOME_APPROVED,
        },
    )
    return {
        "result": result,
        "results": {department_id: result},
        "outcome": OUTCOME_APPROVED,
        "trace": [event],
    }


def record_needs_review(state: BranchState) -> dict[str, Any]:
    department_id = _department_id(state)
    raw_outcome = str(state.get("outcome") or "")
    terminal = (
        OUTCOME_REJECTED
        if raw_outcome == OUTCOME_REJECTED
        else OUTCOME_NEEDS_REVIEW
    )
    result = _branch_result(state, approval_status=terminal)
    event = trace_event(
        event_id=(
            f"{state.get('ticket_id')}:{department_id}:needs_review:"
            f"{result['revision_round']}"
        ),
        node="record_needs_review",
        agent="arbiter",
        department_id=department_id,
        revision=result["revision_round"],
        input_summary={
            "triggers": result["trigger_ids"],
            "arbiter": result["arbiter"],
        },
        output_summary={
            "approval_status": terminal,
            "error": result["error"],
        },
        status="blocked",
    )
    emit(
        None,
        {
            "type": EVENT_APPROVAL_COMPLETED,
            "ticket_id": state.get("ticket_id", ""),
            "department_id": department_id,
            "approval_status": terminal,
            "arbiter": result["arbiter"],
            "trigger_ids": result["trigger_ids"],
        },
    )
    return {
        "result": result,
        "results": {department_id: result},
        "outcome": terminal,
        "trace": [event],
    }


def build_branch_graph(llm: Any, progress: ProgressCallback | None = None) -> Any:
    """Compile one department's approval/revision subgraph."""

    validate_topology(
        BRANCH_NODE_NAMES, BRANCH_CONDITIONAL_TARGETS, BRANCH_STATIC_EDGES
    )
    nodes: dict[str, Callable[[BranchState], dict[str, Any]]] = {
        "arbitrate": arbitrate_branch,
        "await_approval": await_approval,
        "revise_section": lambda state: revise_section(state, llm=llm),
        "record_approved": record_approved,
        "record_needs_review": record_needs_review,
    }
    builder = StateGraph(BranchState)
    for name in BRANCH_NODE_NAMES:
        builder.add_node(name, _check_branch(name, nodes[name]))

    builder.add_edge(START, "arbitrate")
    builder.add_conditional_edges(
        "arbitrate", route_after_arbitrate, BRANCH_CONDITIONAL_TARGETS["arbitrate"]
    )
    builder.add_conditional_edges(
        "await_approval",
        route_after_await,
        BRANCH_CONDITIONAL_TARGETS["await_approval"],
    )
    builder.add_conditional_edges(
        "revise_section",
        route_after_revise,
        BRANCH_CONDITIONAL_TARGETS["revise_section"],
    )
    builder.add_edge("record_approved", END)
    builder.add_edge("record_needs_review", END)
    return builder.compile(name=BRANCH_GRAPH_NAME)


# ---------------------------------------------------------------------------
# Parent graph
# ---------------------------------------------------------------------------


def _validate_handoff(handoff: Any) -> dict[str, Any]:
    if not isinstance(handoff, dict):
        raise ApprovalInputError("The Part 2 handoff is not an object")
    if handoff.get("schema") != RESPONSE_HANDOFF_SCHEMA:
        raise ApprovalInputError(
            "Unsupported response handoff schema: "
            f"{handoff.get('schema')!r}; expected {RESPONSE_HANDOFF_SCHEMA!r}"
        )
    ticket_id = str(handoff.get("ticket_id") or "").strip()
    if not ticket_id:
        raise ApprovalInputError("The Part 2 handoff has no ticket_id")
    metadata = handoff.get("metadata")
    if not isinstance(metadata, dict) or not metadata:
        raise ApprovalInputError("The Part 2 handoff has no metadata")
    entries = handoff.get("departments")
    if not isinstance(entries, list) or not entries:
        raise ApprovalInputError(
            "The Part 2 handoff has no active departments to approve"
        )
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ApprovalInputError("The handoff has a malformed department entry")
        department_id = str(entry.get("department_id") or "").strip().lower()
        if department_id not in DEPARTMENT_IDS:
            raise ApprovalInputError(f"Unknown department id: {department_id}")
        if department_id in seen:
            raise ApprovalInputError(f"Duplicate department: {department_id}")
        if not str(entry.get("draft_content") or "").strip():
            raise ApprovalInputError(
                f"Department {department_id} has no Part 2 draft to approve"
            )
        seen.add(department_id)
    return handoff


def prepare_approval(state: ApprovalState) -> dict[str, Any]:
    handoff = _validate_handoff(state.get("handoff"))
    metadata = dict(handoff.get("metadata") or {})
    ticket_id = str(handoff.get("ticket_id") or "")
    entries = [dict(entry) for entry in handoff.get("departments") or []]
    max_iterations = max(
        1, int(state.get("max_iterations") or settings.max_iterations())
    )
    deadline_at = state.get("deadline_at")
    language = metadata.get("language")
    all_sections = [dict(entry) for entry in entries]
    payloads: list[dict[str, Any]] = []
    for entry in entries:
        department_id = str(entry.get("department_id") or "").strip().lower()
        payloads.append(
            {
                "ticket_id": ticket_id,
                "rfp_id": str(handoff.get("rfp_id") or ""),
                "language": language,
                "ticket_currency": handoff.get("currency") or metadata.get("currency"),
                "department": entry,
                "all_sections": all_sections,
                "metadata": metadata,
                "max_iterations": max_iterations,
                "deadline_at": deadline_at,
                "revision_round": 0,
                "draft_content": str(entry.get("draft_content") or ""),
                "evaluation_result": dict(entry.get("evaluation_result") or {}),
                "commitments": dict(entry.get("commitments") or {}),
                "feedback": "",
                "knowledge": [],
                "trace": [],
            }
        )
        # Keep the payload independent from the parent list.
        payloads[-1]["department"] = dict(entry)

    conflicts = detect_conflicts(all_sections, metadata)
    event = trace_event(
        event_id=f"{ticket_id}:prepare",
        node="prepare",
        agent="approval-orchestrator",
        input_summary={
            "department_ids": [
                str(entry.get("department_id") or "") for entry in entries
            ],
            "handoff_schema": RESPONSE_HANDOFF_SCHEMA,
        },
        output_summary={
            "department_count": len(payloads),
            "conflict_triggers": [
                str(item.get("trigger_id") or "") for item in conflicts
            ],
        },
    )
    emit(
        progress=None,
        event={
            "type": EVENT_APPROVAL_STARTED,
            "ticket_id": ticket_id,
            "department_ids": [
                str(entry.get("department_id") or "") for entry in entries
            ],
        },
    )
    return {
        "ticket_id": ticket_id,
        "rfp_id": str(handoff.get("rfp_id") or ""),
        "metadata": metadata,
        "departments": payloads,
        "max_iterations": max_iterations,
        "deadline_at": deadline_at,
        "outcome": OUTCOME_PREPARED,
        "trace": [event],
    }


def fan_out_departments(state: ApprovalState) -> str | list[Send]:
    payloads = list(state.get("departments") or [])
    if not payloads:
        return "finalize"
    return [Send("department_branch", payload) for payload in payloads]


def finalize_document(state: ApprovalState) -> dict[str, Any]:
    """Join barrier: only an all-approved result can produce a document."""

    results = dict(state.get("results") or {})
    payloads = list(state.get("departments") or [])
    expected = [
        str(payload.get("department", {}).get("department_id") or "").strip().lower()
        for payload in payloads
    ]
    ticket_id = str(state.get("ticket_id") or "")
    handoff = dict(state.get("handoff") or {})
    errors: list[str] = []

    if not expected:
        result = {
            "outcome": OUTCOME_NO_DEPARTMENTS,
            "ticket_id": ticket_id,
            "departments": {},
            "error": "No active departments were available for approval.",
        }
        event = trace_event(
            event_id=f"{ticket_id}:finalize",
            node="finalize_document",
            agent="final-document-synthesizer",
            output_summary={"outcome": OUTCOME_NO_DEPARTMENTS},
            status="blocked",
        )
        emit(progress=None, event={"type": EVENT_APPROVAL_FAILED, **result})
        return {
            "final_document": None,
            "result": result,
            "outcome": OUTCOME_NO_DEPARTMENTS,
            "trace": [event],
        }

    if set(results) != set(expected):
        missing = [department_id for department_id in expected if department_id not in results]
        errors.append(
            "Approval results are incomplete; missing: " + ", ".join(missing)
        )
    for department_id in expected:
        result = dict(results.get(department_id) or {})
        if result.get("outcome") != OUTCOME_APPROVED:
            errors.append(
                f"{department_id} is not approved "
                f"(outcome={result.get('outcome') or 'missing'})"
            )

    if errors:
        result = {
            "outcome": OUTCOME_NEEDS_REVIEW,
            "ticket_id": ticket_id,
            "departments": results,
            "error": "; ".join(errors),
        }
        event = trace_event(
            event_id=f"{ticket_id}:finalize",
            node="finalize_document",
            agent="final-document-synthesizer",
            input_summary={"department_ids": expected},
            output_summary={"outcome": OUTCOME_NEEDS_REVIEW, "error": result["error"]},
            status="blocked",
        )
        emit(progress=None, event={"type": EVENT_APPROVAL_FAILED, **result})
        return {
            "final_document": None,
            "result": result,
            "outcome": OUTCOME_NEEDS_REVIEW,
            "trace": [event],
        }

    approved_sections = [dict(results[department_id]) for department_id in expected]
    try:
        document = build_final_document(handoff, approved_sections)
    except FinalDocumentError as error:
        result = {
            "outcome": OUTCOME_NEEDS_REVIEW,
            "ticket_id": ticket_id,
            "departments": results,
            "error": str(error),
        }
        event = trace_event(
            event_id=f"{ticket_id}:finalize",
            node="finalize_document",
            agent="final-document-synthesizer",
            input_summary={"department_ids": expected},
            output_summary={"outcome": OUTCOME_NEEDS_REVIEW, "error": str(error)},
            status="blocked",
        )
        emit(progress=None, event={"type": EVENT_APPROVAL_FAILED, **result})
        return {
            "final_document": None,
            "result": result,
            "outcome": OUTCOME_NEEDS_REVIEW,
            "trace": [event],
        }

    result = {
        "outcome": OUTCOME_COMPLETED,
        "ticket_id": ticket_id,
        "departments": results,
        "final_document": document,
        "error": "",
    }
    event = trace_event(
        event_id=f"{ticket_id}:finalize",
        node="finalize_document",
        agent="final-document-synthesizer",
        input_summary={"department_ids": expected},
        output_summary={
            "outcome": OUTCOME_COMPLETED,
            "currency": document.get("currency"),
            "content_chars": len(str(document.get("content_markdown") or "")),
        },
    )
    emit(
        progress=None,
        event={
            "type": EVENT_FINAL_DOCUMENT_GENERATED,
            "ticket_id": ticket_id,
            "currency": document.get("currency"),
            "generated_at": document.get("generated_at"),
        },
    )
    return {
        "final_document": document,
        "result": result,
        "outcome": OUTCOME_COMPLETED,
        "trace": [event],
    }


def build_graph(
    llm: Any | None = None,
    *,
    checkpointer: Any,
    progress: ProgressCallback | None = None,
    retrieve_fn: Any | None = None,
) -> Any:
    """Build and compile the parent approval graph with a durable checkpointer."""

    if checkpointer is None:
        raise ValueError(
            "The approval graph requires a checkpointer; use PostgresSaver in "
            "production or MemorySaver in tests"
        )
    resolved_llm = llm if llm is not None else get_llm()
    validate_topology(PARENT_NODE_NAMES, PARENT_CONDITIONAL_TARGETS, PARENT_STATIC_EDGES)
    branch_graph = build_branch_graph(resolved_llm, progress)
    nodes = {
        "prepare": _check_parent("prepare", prepare_approval),
        "finalize_document": _check_parent("finalize_document", finalize_document),
    }
    builder = StateGraph(ApprovalState)
    for name in PARENT_NODE_NAMES:
        if name == "department_branch":
            continue
        builder.add_node(name, nodes[name])
    builder.add_node("department_branch", branch_graph)
    builder.add_edge(START, "prepare")
    builder.add_conditional_edges(
        "prepare", fan_out_departments, PARENT_CONDITIONAL_TARGETS["prepare"]
    )
    builder.add_edge("department_branch", "finalize_document")
    builder.add_edge("finalize_document", END)
    return builder.compile(checkpointer=checkpointer, name=GRAPH_NAME)


__all__ = [
    "ApprovalDeadlineExceeded",
    "ApprovalInputError",
    "ApprovalResultError",
    "BRANCH_GRAPH_NAME",
    "BRANCH_NODE_NAMES",
    "BRANCH_STATIC_EDGES",
    "BRANCH_CONDITIONAL_TARGETS",
    "GRAPH_NAME",
    "PARENT_CONDITIONAL_TARGETS",
    "PARENT_NODE_NAMES",
    "PARENT_STATIC_EDGES",
    "arbitrate_branch",
    "await_approval",
    "build_branch_graph",
    "build_graph",
    "fan_out_departments",
    "finalize_document",
    "prepare_approval",
    "record_approved",
    "record_needs_review",
    "revise_section",
    "route_after_arbitrate",
    "route_after_await",
    "route_after_revise",
]
