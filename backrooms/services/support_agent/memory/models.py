"""Typed models for the support agent's approved episodic memory."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class MemoryKind(str, Enum):
    """The only kinds of fact the agent may propose, per the BRIEFING."""

    CORRECTED_ESCALATION_PROCEDURE = "corrected_escalation_procedure"
    CLIENT_PREFERENCE = "client_preference"
    INCIDENT_PATTERN = "incident_pattern"


class BusinessLine(str, Enum):
    """Nexova's three lines plus cross-cutting operational knowledge."""

    HEADHUNTING = "headhunting"
    SUPPORT_OUTSOURCING = "support_outsourcing"
    CORPORATE_TRAINING = "corporate_training"
    CROSS_CUTTING = "cross_cutting"


class Decision(str, Enum):
    """Explicit decision labels for a pending proposal."""

    APPROVE = "approve"
    REJECT = "reject"
    EDIT = "edit"
    UNRELATED = "unrelated"
    AMBIGUOUS = "ambiguous"


AUDIT_PROPOSED = "proposed"
AUDIT_APPROVED = "approved"
AUDIT_REJECTED = "rejected"
AUDIT_EDITED = "edited"
AUDIT_DISCARDED = "discarded"
AUDIT_BLOCKED = "blocked"
AUDIT_EXPIRED = "expired"

AUDIT_DECISIONS = frozenset(
    {
        AUDIT_PROPOSED,
        AUDIT_APPROVED,
        AUDIT_REJECTED,
        AUDIT_EDITED,
        AUDIT_DISCARDED,
        AUDIT_BLOCKED,
        AUDIT_EXPIRED,
    }
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


@dataclass(frozen=True)
class MemoryFact:
    """One approved, business-line-tagged fact in the persistent store."""

    fact_id: str
    kind: str
    business_line: str
    text: str
    normalized_key: str
    version: int = 1
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    last_used_at: str = field(default_factory=utc_now_iso)
    last_used_ts: float = field(default_factory=time.time)
    author_user_id: str = ""
    source_conversation_id: str = ""
    source_run_id: str = ""

    def to_mapping(self) -> dict[str, str]:
        return {
            "fact_id": self.fact_id,
            "kind": self.kind,
            "business_line": self.business_line,
            "text": self.text,
            "normalized_key": self.normalized_key,
            "version": str(self.version),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_used_at": self.last_used_at,
            "last_used_ts": str(self.last_used_ts),
            "author_user_id": self.author_user_id,
            "source_conversation_id": self.source_conversation_id,
            "source_run_id": self.source_run_id,
        }

    @classmethod
    def from_mapping(cls, mapping: dict[str, Any]) -> "MemoryFact":
        def _int(value: Any, default: int) -> int:
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        def _float(value: Any, default: float) -> float:
            try:
                return float(value)
            except (TypeError, ValueError):
                return default

        return cls(
            fact_id=str(mapping.get("fact_id", "")),
            kind=str(mapping.get("kind", "")),
            business_line=str(mapping.get("business_line", "")),
            text=str(mapping.get("text", "")),
            normalized_key=str(mapping.get("normalized_key", "")),
            version=_int(mapping.get("version"), 1),
            created_at=str(mapping.get("created_at", "")),
            updated_at=str(mapping.get("updated_at", "")),
            last_used_at=str(mapping.get("last_used_at", "")),
            last_used_ts=_float(mapping.get("last_used_ts"), 0.0),
            author_user_id=str(mapping.get("author_user_id", "")),
            source_conversation_id=str(mapping.get("source_conversation_id", "")),
            source_run_id=str(mapping.get("source_run_id", "")),
        )

    def to_context(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "kind": self.kind,
            "business_line": self.business_line,
            "text": self.text,
        }


@dataclass(frozen=True)
class PendingProposal:
    """One unresolved memory proposal tied to a conversation."""

    proposal_id: str
    conversation_id: str
    kind: str
    business_line: str
    text: str
    normalized_key: str
    originating_message: str
    proposed_at: str
    user_id: str = ""
    expires_at: float = 0.0

    def is_expired(self, now: float | None = None) -> bool:
        return self.expires_at > 0 and (now or time.time()) >= self.expires_at

    def to_mapping(self) -> dict[str, str]:
        return {
            "proposal_id": self.proposal_id,
            "conversation_id": self.conversation_id,
            "kind": self.kind,
            "business_line": self.business_line,
            "text": self.text,
            "normalized_key": self.normalized_key,
            "originating_message": self.originating_message,
            "proposed_at": self.proposed_at,
            "user_id": self.user_id,
            "expires_at": str(self.expires_at),
        }

    @classmethod
    def from_mapping(cls, mapping: dict[str, Any]) -> "PendingProposal":
        try:
            expires_at = float(mapping.get("expires_at") or 0)
        except (TypeError, ValueError):
            expires_at = 0.0
        return cls(
            proposal_id=str(mapping.get("proposal_id", "")),
            conversation_id=str(mapping.get("conversation_id", "")),
            kind=str(mapping.get("kind", "")),
            business_line=str(mapping.get("business_line", "")),
            text=str(mapping.get("text", "")),
            normalized_key=str(mapping.get("normalized_key", "")),
            originating_message=str(mapping.get("originating_message", "")),
            proposed_at=str(mapping.get("proposed_at", "")),
            user_id=str(mapping.get("user_id", "")),
            expires_at=expires_at,
        )


@dataclass(frozen=True)
class ProposalDecision:
    """A classified user decision against a pending proposal."""

    decision: str
    edited_text: str | None = None
    remainder_question: str | None = None
    reason: str = ""


@dataclass
class MemoryAuditEntry:
    """One append-only audit record for the proposal lifecycle."""

    entry_id: str
    conversation_id: str
    user_id: str
    run_id: str
    proposal_id: str
    fact_id: str
    kind: str
    business_line: str
    text: str
    decision: str
    reason: str
    originating_message: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "conversation_id": self.conversation_id,
            "user_id": self.user_id,
            "run_id": self.run_id,
            "proposal_id": self.proposal_id,
            "fact_id": self.fact_id,
            "kind": self.kind,
            "business_line": self.business_line,
            "text": self.text,
            "decision": self.decision,
            "reason": self.reason,
            "originating_message": self.originating_message,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "MemoryAuditEntry":
        return cls(
            entry_id=str(payload.get("entry_id", "")),
            conversation_id=str(payload.get("conversation_id", "")),
            user_id=str(payload.get("user_id", "")),
            run_id=str(payload.get("run_id", "")),
            proposal_id=str(payload.get("proposal_id", "")),
            fact_id=str(payload.get("fact_id", "")),
            kind=str(payload.get("kind", "")),
            business_line=str(payload.get("business_line", "")),
            text=str(payload.get("text", "")),
            decision=str(payload.get("decision", "")),
            reason=str(payload.get("reason", "")),
            originating_message=str(payload.get("originating_message", "")),
            created_at=str(payload.get("created_at", "")),
        )
