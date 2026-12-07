"""Consolidation helpers: stable fingerprints and LRU eviction ordering."""

from __future__ import annotations

import hashlib
from typing import Sequence

from .guard import normalize_text
from .models import MemoryFact


def fact_fingerprint(business_line: str, kind: str, normalized_text: str) -> str:
    """A stable dedupe key for a fact within its business line and kind."""

    payload = f"{business_line}:{kind}:{normalize_text(normalized_text)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fingerprint_for(business_line: str, kind: str, text: str) -> str:
    return fact_fingerprint(business_line, kind, text)


def eviction_ids(facts: Sequence[MemoryFact], max_per_line: int) -> list[str]:
    """Return ids to evict so a business line stays within its cap (LRU)."""

    if max_per_line <= 0 or len(facts) <= max_per_line:
        return []
    ordered = sorted(
        facts,
        key=lambda fact: (fact.last_used_ts, fact.created_at, fact.fact_id),
    )
    return [fact.fact_id for fact in ordered[: len(facts) - max_per_line]]
