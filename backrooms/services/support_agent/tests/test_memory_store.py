"""In-memory store behaviour: dedupe, caps, search, pending, and audit."""

from __future__ import annotations

import time

from services.support_agent.memory.consolidation import fingerprint_for
from services.support_agent.memory.models import (
    MemoryAuditEntry,
    MemoryFact,
    PendingProposal,
    new_id,
)
from services.support_agent.memory.store import InMemoryMemoryStore


def _fact(text: str, *, business_line="support_outsourcing", kind="corrected_escalation_procedure") -> MemoryFact:
    return MemoryFact(
        fact_id=new_id("fact"),
        kind=kind,
        business_line=business_line,
        text=text,
        normalized_key=fingerprint_for(business_line, kind, text),
    )


def _pending(conversation_id="conv-1", *, expires_in=60) -> PendingProposal:
    return PendingProposal(
        proposal_id=new_id("prop"),
        conversation_id=conversation_id,
        kind="client_preference",
        business_line="support_outsourcing",
        text="Finance clients want email confirmation before closure.",
        normalized_key="fp",
        originating_message="finance clients prefer email",
        proposed_at="2026-12-06T00:00:00+00:00",
        user_id="7",
        expires_at=time.time() + expires_in,
    )


def test_add_and_search_fact():
    store = InMemoryMemoryStore()
    fact = _fact("Payroll tickets for retail clients now resolve in 24 hours.")

    saved, action = store.add_fact(fact)

    assert action == "created"
    results = store.search_facts("how long do payroll tickets for retail clients take?")
    assert [item.fact_id for item in results] == [saved.fact_id]


def test_duplicate_supersedes_instead_of_duplicating():
    store = InMemoryMemoryStore()
    first = _fact("Payroll tickets for retail clients now resolve in 24 hours.")
    store.add_fact(first)

    replacement = _fact("Payroll tickets for retail clients now resolve in 24 hours.")
    saved, action = store.add_fact(replacement)

    assert action == "superseded"
    assert saved.fact_id == first.fact_id
    assert saved.version == 2
    assert len(store.list_facts()) == 1


def test_cap_evicts_least_recently_used():
    store = InMemoryMemoryStore()
    first = _fact("Retail payroll tickets resolve in 24 hours.")
    store.add_fact(first, max_per_line=2)
    store.add_fact(_fact("Retail payroll tickets resolve in 12 hours."), max_per_line=2)
    store.add_fact(_fact("Retail payroll tickets resolve in 6 hours."), max_per_line=2)

    ids = [fact.fact_id for fact in store.list_facts()]

    assert len(ids) == 2
    assert first.fact_id not in ids


def test_pending_lifecycle_and_expiry():
    store = InMemoryMemoryStore()
    proposal = _pending()
    store.set_pending(proposal)

    assert store.get_pending("conv-1") == proposal
    assert proposal.is_expired() is False

    expired = _pending("conv-2", expires_in=-1)
    assert expired.is_expired() is True

    store.clear_pending("conv-1")
    assert store.get_pending("conv-1") is None


def test_audit_is_append_only_and_filterable():
    store = InMemoryMemoryStore()
    for conversation_id in ("conv-a", "conv-a", "conv-b"):
        store.append_audit(
            MemoryAuditEntry(
                entry_id=new_id("audit"),
                conversation_id=conversation_id,
                user_id="7",
                run_id="run",
                proposal_id="prop",
                fact_id="",
                kind="client_preference",
                business_line="support_outsourcing",
                text="fact",
                decision="proposed",
                reason="test",
                originating_message="q",
                created_at="2026-12-06T00:00:00+00:00",
            )
        )

    assert len(store.list_audit("conv-a")) == 2
    assert len(store.list_audit("conv-b")) == 1
    assert len(store.list_audit()) == 3


def test_clear_resets_everything():
    store = InMemoryMemoryStore()
    store.add_fact(_fact("Retail payroll tickets resolve in 24 hours."))
    store.set_pending(_pending())

    store.clear()

    assert store.list_facts() == []
    assert store.get_pending("conv-1") is None
    assert store.list_audit() == []
