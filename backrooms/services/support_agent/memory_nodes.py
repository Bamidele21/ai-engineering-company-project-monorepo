"""Graph nodes that read, propose, and confirm episodic memory."""

from __future__ import annotations

import logging
import time
from typing import Any

from .guardrails import isolation, observability
from .guardrails.models import (
    ACTION_SANITIZE,
    FAILURE_SECURITY,
    GUARDRAIL_EXTERNAL,
)
from .memory import confirmation, guard, self_eval
from .memory.consolidation import fingerprint_for
from .memory.models import (
    AUDIT_APPROVED,
    AUDIT_BLOCKED,
    AUDIT_DISCARDED,
    AUDIT_EDITED,
    AUDIT_EXPIRED,
    AUDIT_PROPOSED,
    AUDIT_REJECTED,
    Decision,
    MemoryAuditEntry,
    MemoryFact,
    PendingProposal,
    new_id,
    utc_now_iso,
)
from .memory.store import (
    default_fact_ttl_seconds,
    default_max_per_line,
    default_pending_ttl_seconds,
    get_memory_store,
)
from .state import (
    OUTCOME_ERROR,
    OUTCOME_GENERAL_ANSWERED,
    OUTCOME_GUARDRAIL_BLOCKED,
    OUTCOME_INVALID_INPUT,
    OUTCOME_MEMORY_ACK,
)

logger = logging.getLogger("nexova.agent.memory")

ACK_APPROVED = "Got it — I'll remember that for next time."
ACK_EDITED = "Updated — I've saved the corrected version for next time."
ACK_REJECTED = "Understood — I won't save that."
ACK_DISCARDED = (
    "I wasn't sure you wanted me to save that, so I've discarded it."
)
ACK_BLOCKED = (
    "I can't store that kind of information, so I've discarded it."
)
DEFAULT_ACK = "Okay."

MEMORY_PROPOSAL_PROMPT = "\n\nWant me to remember that for next time?"


def _build_fact(
    state: dict[str, Any], pending: PendingProposal, text: str
) -> MemoryFact:
    return MemoryFact(
        fact_id=new_id("fact"),
        kind=pending.kind,
        business_line=pending.business_line,
        text=text,
        normalized_key=fingerprint_for(pending.business_line, pending.kind, text),
        author_user_id=str(state.get("user_id") or ""),
        source_conversation_id=str(state.get("conversation_id") or ""),
        source_run_id=str(state.get("run_id") or ""),
    )


def _entry(
    state: dict[str, Any],
    *,
    proposal_id: str,
    fact_id: str,
    kind: str,
    business_line: str,
    text: str,
    decision: str,
    reason: str,
    originating_message: str,
) -> MemoryAuditEntry:
    return MemoryAuditEntry(
        entry_id=new_id("audit"),
        conversation_id=str(state.get("conversation_id") or ""),
        user_id=str(state.get("user_id") or ""),
        run_id=str(state.get("run_id") or ""),
        proposal_id=proposal_id,
        fact_id=fact_id,
        kind=kind,
        business_line=business_line,
        text=text,
        decision=decision,
        reason=reason,
        originating_message=originating_message,
        created_at=utc_now_iso(),
    )


def _safe_append(store: Any, entry: MemoryAuditEntry) -> None:
    try:
        store.append_audit(entry)
    except Exception as error:  # noqa: BLE001 - auditing must not break a turn
        logger.warning("memory: could not append audit entry: %s", error)


def _audit_pending(
    state: dict[str, Any],
    store: Any,
    pending: PendingProposal,
    decision: str,
    reason: str,
    fact_id: str = "",
) -> None:
    _safe_append(
        store,
        _entry(
            state,
            proposal_id=pending.proposal_id,
            fact_id=fact_id,
            kind=pending.kind,
            business_line=pending.business_line,
            text=pending.text,
            decision=decision,
            reason=reason,
            originating_message=pending.originating_message,
        ),
    )


def _apply_decision(
    state: dict[str, Any],
    store: Any,
    pending: PendingProposal,
    decision: confirmation.ProposalDecision,
) -> dict[str, Any]:
    label = AUDIT_DISCARDED
    applied = False
    fact_id = ""
    ack: str | None = None
    reason = decision.reason

    if decision.decision == Decision.APPROVE.value:
        result = guard.evaluate(pending.text, pending.kind, pending.business_line)
        if result.allowed:
            fact = _build_fact(state, pending, pending.text)
            saved, _action = store.add_fact(
                fact,
                ttl_seconds=default_fact_ttl_seconds(),
                max_per_line=default_max_per_line(),
            )
            fact_id = saved.fact_id
            applied = True
            label = AUDIT_APPROVED
            ack = ACK_APPROVED
        else:
            label = AUDIT_BLOCKED
            reason = result.reason
            ack = ACK_BLOCKED
    elif decision.decision == Decision.EDIT.value:
        edited = (decision.edited_text or "").strip()
        result = guard.evaluate(edited, pending.kind, pending.business_line)
        if edited and result.allowed:
            fact = _build_fact(state, pending, edited)
            saved, _action = store.add_fact(
                fact,
                ttl_seconds=default_fact_ttl_seconds(),
                max_per_line=default_max_per_line(),
            )
            fact_id = saved.fact_id
            applied = True
            label = AUDIT_EDITED
            ack = ACK_EDITED
        else:
            label = AUDIT_BLOCKED
            reason = result.reason or "edit_not_storable"
            ack = ACK_BLOCKED
    elif decision.decision == Decision.REJECT.value:
        label = AUDIT_REJECTED
        ack = ACK_REJECTED
    elif decision.decision == Decision.AMBIGUOUS.value:
        label = AUDIT_DISCARDED
        reason = reason or "ambiguous"
        ack = ACK_DISCARDED
    else:
        label = AUDIT_DISCARDED
        reason = reason or "user_changed_topic"

    _audit_pending(state, store, pending, label, reason, fact_id=fact_id)

    update: dict[str, Any] = {
        "memory_decision": {
            "proposal_id": pending.proposal_id,
            "decision": label,
            "applied": applied,
            "reason": reason,
        }
    }
    remainder = decision.remainder_question
    if remainder and decision.decision in {
        Decision.APPROVE.value,
        Decision.REJECT.value,
        Decision.EDIT.value,
    }:
        update["question"] = remainder.strip()
    elif ack:
        update["proposal_ack_text"] = ack
        update["outcome"] = OUTCOME_MEMORY_ACK
    return update


def resolve_pending(state: dict[str, Any]) -> dict[str, Any]:
    """Resolve any pending proposal against the user's latest message."""

    conversation_id = str(state.get("conversation_id") or "").strip()
    if not conversation_id:
        return {}
    try:
        store = get_memory_store()
        pending = store.get_pending(conversation_id)
    except Exception as error:  # noqa: BLE001 - memory must not break a turn
        logger.warning("memory: could not read pending proposal: %s", error)
        return {}
    if pending is None:
        return {}

    if pending.is_expired():
        try:
            store.clear_pending(conversation_id)
        except Exception:  # noqa: BLE001
            pass
        _audit_pending(state, store, pending, AUDIT_EXPIRED, "pending_expired")
        return {
            "memory_decision": {
                "proposal_id": pending.proposal_id,
                "decision": AUDIT_EXPIRED,
                "applied": False,
                "reason": "expired",
            }
        }

    try:
        decision = confirmation.classify_confirmation(
            str(state.get("question") or ""), pending
        )
    except Exception as error:  # noqa: BLE001 - never break the turn on a classifier bug
        logger.warning("memory: decision classifier failed: %s", error)
        decision = confirmation.ProposalDecision(
            decision=Decision.AMBIGUOUS.value, reason="classifier_error"
        )
    update = _apply_decision(state, store, pending, decision)
    try:
        store.clear_pending(conversation_id)
    except Exception:  # noqa: BLE001
        pass
    return update


def route_after_resolve(state: dict[str, Any]) -> str:
    if state.get("proposal_ack_text"):
        return "proposal_ack"
    return "guard_input"


def recall_memory(state: dict[str, Any]) -> dict[str, Any]:
    """Load approved facts relevant to the current question (best effort).

    Approved facts are still text: an instruction-like marker inside a stored
    fact is neutralised before it can reach the generation prompt, so a
    poisoned memory cannot become a system instruction.
    """

    question = str(state.get("question") or "")
    try:
        facts = get_memory_store().search_facts(question, limit=5)
    except Exception as error:  # noqa: BLE001 - recall must not break a turn
        logger.warning("memory: recall failed: %s", error)
        facts = []

    context: list[dict[str, Any]] = []
    findings: list[Any] = []
    for index, fact in enumerate(facts):
        item = fact.to_context()
        sanitized = isolation.sanitize_text(
            str(item.get("text") or ""), location=f"memory[{index}].text"
        )
        item["text"] = sanitized.text
        findings.extend(sanitized.findings)
        context.append(item)

    for finding in findings:
        observability.record_event(
            guardrail=GUARDRAIL_EXTERNAL,
            failure_type=FAILURE_SECURITY,
            action=ACTION_SANITIZE,
            reason=finding.rule,
            run_id=str(state.get("run_id") or ""),
            conversation_id=str(state.get("conversation_id") or ""),
        )

    update: dict[str, Any] = {"memory_context": context}
    if findings:
        update["content_findings"] = [
            finding.to_trace() for finding in findings
        ]
    return update


def self_evaluate(state: dict[str, Any]) -> dict[str, Any]:
    """Propose a memory update for the user, never writing it directly."""

    conversation_id = str(state.get("conversation_id") or "").strip()
    if not conversation_id:
        return {}
    if state.get("outcome") in {
        OUTCOME_ERROR,
        OUTCOME_INVALID_INPUT,
        OUTCOME_MEMORY_ACK,
        OUTCOME_GENERAL_ANSWERED,
        OUTCOME_GUARDRAIL_BLOCKED,
    }:
        return {}

    try:
        store = get_memory_store()
        if store.get_pending(conversation_id) is not None:
            return {}
    except Exception as error:  # noqa: BLE001
        logger.warning("memory: could not check pending proposal: %s", error)
        return {}

    question = str(state.get("question") or "")
    answer = str(state.get("answer") or "")
    result = self_eval.evaluate_memory(question, answer)

    if result.blocked_reason:
        _safe_append(
            store,
            _entry(
                state,
                proposal_id="",
                fact_id="",
                kind=result.candidate_kind,
                business_line=result.candidate_business_line,
                text=result.candidate_text,
                decision=AUDIT_BLOCKED,
                reason=result.blocked_reason,
                originating_message=question,
            ),
        )
        return {}

    proposal = result.proposal
    if proposal is None:
        return {}

    ttl = default_pending_ttl_seconds()
    pending = PendingProposal(
        proposal_id=new_id("prop"),
        conversation_id=conversation_id,
        kind=proposal.kind,
        business_line=proposal.business_line,
        text=proposal.text,
        normalized_key=proposal.normalized_key,
        originating_message=question,
        proposed_at=utc_now_iso(),
        user_id=str(state.get("user_id") or ""),
        expires_at=time.time() + ttl,
    )
    try:
        store.set_pending(pending, ttl)
    except Exception as error:  # noqa: BLE001
        logger.warning("memory: could not store pending proposal: %s", error)
        return {}
    _audit_pending(state, store, pending, AUDIT_PROPOSED, proposal.reason)

    answer_text = answer.rstrip()
    appended = (
        f"{answer_text}{MEMORY_PROPOSAL_PROMPT}"
        if answer_text
        else MEMORY_PROPOSAL_PROMPT.strip()
    )
    return {
        "answer": appended,
        "memory_proposal": {
            "proposal_id": pending.proposal_id,
            "kind": pending.kind,
            "business_line": pending.business_line,
            "text": pending.text,
        },
    }


def proposal_ack(state: dict[str, Any]) -> dict[str, Any]:
    """Acknowledge a resolved proposal without running a new lookup."""

    return {
        "answer": str(state.get("proposal_ack_text") or DEFAULT_ACK),
        "outcome": OUTCOME_MEMORY_ACK,
    }
