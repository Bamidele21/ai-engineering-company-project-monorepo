"""Explicit read/write store for approved episodic memory.

Redis is the production backend (episodic, keyed, TTL-bounded, auditable). An
in-memory implementation backs hermetic tests and host runs without Redis. Both
implement the same ``MemoryStore`` behaviour; memory always lives in the
separate ``nexova:mem:*`` namespace, never in the company knowledge collection.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import replace
from typing import Any, Protocol, Sequence, runtime_checkable

from .consolidation import eviction_ids
from .models import (
    MemoryAuditEntry,
    MemoryFact,
    PendingProposal,
)
from .util import tokens

logger = logging.getLogger("nexova.agent.memory")

PREFIX = "nexova:mem"
DEFAULT_FACT_TTL_SECONDS = 90 * 24 * 60 * 60
DEFAULT_PENDING_TTL_SECONDS = 24 * 60 * 60
DEFAULT_MAX_PER_LINE = 50
DEFAULT_AUDIT_LIMIT = 5000

MEMORY_BACKEND_ENV = "MEMORY_BACKEND"
REDIS_URL_ENV = "REDIS_URL"


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def default_fact_ttl_seconds() -> int:
    return _env_int("AGENT_MEMORY_FACT_TTL_SECONDS", DEFAULT_FACT_TTL_SECONDS)


def default_pending_ttl_seconds() -> int:
    return _env_int("AGENT_MEMORY_PENDING_TTL_SECONDS", DEFAULT_PENDING_TTL_SECONDS)


def default_max_per_line() -> int:
    return _env_int("AGENT_MEMORY_MAX_PER_LINE", DEFAULT_MAX_PER_LINE)


def default_audit_limit() -> int:
    return _env_int("AGENT_MEMORY_AUDIT_LIMIT", DEFAULT_AUDIT_LIMIT)


@runtime_checkable
class MemoryStore(Protocol):
    """The only interface the agent uses to read or write memory."""

    def add_fact(
        self,
        fact: MemoryFact,
        *,
        ttl_seconds: int | None = None,
        max_per_line: int | None = None,
    ) -> tuple[MemoryFact, str]: ...

    def search_facts(self, query: str, *, limit: int = 5) -> list[MemoryFact]: ...

    def list_facts(self, business_line: str | None = None) -> list[MemoryFact]: ...

    def get_pending(self, conversation_id: str) -> PendingProposal | None: ...

    def set_pending(self, proposal: PendingProposal, ttl_seconds: int | None = None) -> None: ...

    def clear_pending(self, conversation_id: str) -> None: ...

    def append_audit(self, entry: MemoryAuditEntry) -> None: ...

    def list_audit(
        self, conversation_id: str | None = None, limit: int = 100
    ) -> list[MemoryAuditEntry]: ...

    def clear(self) -> None: ...

    def close(self) -> None: ...


def _rank_facts(facts: Sequence[MemoryFact], query: str, limit: int) -> list[MemoryFact]:
    wanted = tokens(query)
    if not wanted:
        ordered = sorted(facts, key=lambda fact: fact.last_used_ts, reverse=True)
        return ordered[:limit]

    wanted_set = set(wanted)
    scored: list[tuple[int, float, MemoryFact]] = []
    for fact in facts:
        overlap = wanted_set.intersection(tokens(fact.text))
        if overlap:
            scored.append((len(overlap), fact.last_used_ts, fact))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


class InMemoryMemoryStore:
    """Non-persistent store for tests and offline runs."""

    def __init__(self) -> None:
        self._facts: dict[str, MemoryFact] = {}
        self._dedupe: dict[tuple[str, str, str], str] = {}
        self._pending: dict[str, PendingProposal] = {}
        self._audit: list[MemoryAuditEntry] = []
        self._lock = threading.Lock()

    def add_fact(
        self,
        fact: MemoryFact,
        *,
        ttl_seconds: int | None = None,
        max_per_line: int | None = None,
    ) -> tuple[MemoryFact, str]:
        cap = max_per_line if max_per_line is not None else default_max_per_line()
        with self._lock:
            key = (fact.business_line, fact.kind, fact.normalized_key)
            existing_id = self._dedupe.get(key)
            if existing_id and existing_id in self._facts:
                existing = self._facts[existing_id]
                updated = MemoryFact(
                    fact_id=existing.fact_id,
                    kind=existing.kind,
                    business_line=existing.business_line,
                    text=fact.text,
                    normalized_key=existing.normalized_key,
                    version=existing.version + 1,
                    created_at=existing.created_at,
                    updated_at=fact.updated_at,
                    last_used_at=fact.last_used_at,
                    last_used_ts=fact.last_used_ts,
                    author_user_id=fact.author_user_id or existing.author_user_id,
                    source_conversation_id=(
                        fact.source_conversation_id or existing.source_conversation_id
                    ),
                    source_run_id=fact.source_run_id or existing.source_run_id,
                )
                self._facts[existing_id] = updated
                return updated, "superseded"

            self._facts[fact.fact_id] = fact
            self._dedupe[key] = fact.fact_id
            self._enforce_cap(fact.business_line, cap)
            return fact, "created"

    def _enforce_cap(self, business_line: str, cap: int) -> None:
        facts = [
            fact for fact in self._facts.values()
            if fact.business_line == business_line
        ]
        for fact_id in eviction_ids(facts, cap):
            fact = self._facts.pop(fact_id, None)
            if fact is not None:
                self._dedupe.pop(
                    (fact.business_line, fact.kind, fact.normalized_key), None
                )

    def search_facts(self, query: str, *, limit: int = 5) -> list[MemoryFact]:
        with self._lock:
            ranked = _rank_facts(list(self._facts.values()), query, limit)
            for fact in ranked:
                refreshed = replace(
                    fact, last_used_at=_now_iso(), last_used_ts=time.time()
                )
                self._facts[fact.fact_id] = refreshed
            return [self._facts[fact.fact_id] for fact in ranked]

    def list_facts(self, business_line: str | None = None) -> list[MemoryFact]:
        with self._lock:
            facts = list(self._facts.values())
        if business_line is None:
            return facts
        return [fact for fact in facts if fact.business_line == business_line]

    def get_pending(self, conversation_id: str) -> PendingProposal | None:
        with self._lock:
            return self._pending.get(conversation_id)

    def set_pending(
        self, proposal: PendingProposal, ttl_seconds: int | None = None
    ) -> None:
        with self._lock:
            self._pending[proposal.conversation_id] = proposal

    def clear_pending(self, conversation_id: str) -> None:
        with self._lock:
            self._pending.pop(conversation_id, None)

    def append_audit(self, entry: MemoryAuditEntry) -> None:
        with self._lock:
            self._audit.append(entry)

    def list_audit(
        self, conversation_id: str | None = None, limit: int = 100
    ) -> list[MemoryAuditEntry]:
        with self._lock:
            entries = list(reversed(self._audit))
        if conversation_id is not None:
            entries = [
                entry for entry in entries
                if entry.conversation_id == conversation_id
            ]
        return entries[:limit]

    def clear(self) -> None:
        with self._lock:
            self._facts.clear()
            self._dedupe.clear()
            self._pending.clear()
            self._audit.clear()

    def close(self) -> None:
        return None


class RedisMemoryStore:
    """Production store: episodic facts, pending proposals, and audit in Redis."""

    def __init__(self, url: str, *, prefix: str = PREFIX) -> None:
        import redis

        self._prefix = prefix
        self._client = redis.Redis.from_url(url, decode_responses=True)

    def ping(self) -> bool:
        return bool(self._client.ping())

    def _key(self, *parts: str) -> str:
        return ":".join((self._prefix, *parts))

    def _fact_key(self, fact_id: str) -> str:
        return self._key("fact", fact_id)

    def _pending_key(self, conversation_id: str) -> str:
        return self._key("pending", conversation_id)

    def _dedupe_key(self, business_line: str, kind: str, normalized_key: str) -> str:
        return self._key("key", business_line, kind, normalized_key)

    def _index_key(self, business_line: str) -> str:
        return self._key("index", business_line)

    def _all_index_key(self) -> str:
        return self._key("index", "__all__")

    def _lru_key(self, business_line: str) -> str:
        return self._key("lru", business_line)

    def _audit_key(self) -> str:
        return self._key("audit")

    def add_fact(
        self,
        fact: MemoryFact,
        *,
        ttl_seconds: int | None = None,
        max_per_line: int | None = None,
    ) -> tuple[MemoryFact, str]:
        ttl = ttl_seconds if ttl_seconds is not None else default_fact_ttl_seconds()
        cap = max_per_line if max_per_line is not None else default_max_per_line()
        dedupe_key = self._dedupe_key(
            fact.business_line, fact.kind, fact.normalized_key
        )
        existing_id = self._client.get(dedupe_key)
        now = time.time()

        if existing_id and self._client.exists(self._fact_key(existing_id)):
            existing = MemoryFact.from_mapping(
                self._client.hgetall(self._fact_key(existing_id))
            )
            updated = MemoryFact(
                fact_id=existing.fact_id,
                kind=existing.kind,
                business_line=existing.business_line,
                text=fact.text,
                normalized_key=existing.normalized_key,
                version=existing.version + 1,
                created_at=existing.created_at,
                updated_at=fact.updated_at,
                last_used_at=fact.last_used_at,
                last_used_ts=now,
                author_user_id=fact.author_user_id or existing.author_user_id,
                source_conversation_id=(
                    fact.source_conversation_id or existing.source_conversation_id
                ),
                source_run_id=fact.source_run_id or existing.source_run_id,
            )
            self._client.hset(
                self._fact_key(existing.fact_id), mapping=updated.to_mapping()
            )
            self._client.expire(self._fact_key(existing.fact_id), ttl)
            self._client.expire(dedupe_key, ttl)
            self._client.zadd(self._lru_key(updated.business_line), {updated.fact_id: now})
            return updated, "superseded"

        fact_key = self._fact_key(fact.fact_id)
        self._client.hset(fact_key, mapping=fact.to_mapping())
        self._client.expire(fact_key, ttl)
        self._client.sadd(self._index_key(fact.business_line), fact.fact_id)
        self._client.sadd(self._all_index_key(), fact.fact_id)
        self._client.zadd(self._lru_key(fact.business_line), {fact.fact_id: now})
        self._client.set(dedupe_key, fact.fact_id, ex=ttl)
        self._enforce_cap(fact.business_line, cap)
        return fact, "created"

    def _enforce_cap(self, business_line: str, cap: int) -> None:
        self._prune(business_line)
        index_key = self._index_key(business_line)
        while cap > 0 and self._client.scard(index_key) > cap:
            victims = self._client.zrange(self._lru_key(business_line), 0, 0)
            if not victims:
                break
            fact_id = victims[0]
            mapping = self._client.hgetall(self._fact_key(fact_id))
            if mapping:
                fact = MemoryFact.from_mapping(mapping)
                self._client.delete(
                    self._dedupe_key(
                        fact.business_line, fact.kind, fact.normalized_key
                    )
                )
            self._client.delete(self._fact_key(fact_id))
            self._client.srem(index_key, fact_id)
            self._client.srem(self._all_index_key(), fact_id)
            self._client.zrem(self._lru_key(business_line), fact_id)

    def _prune(self, business_line: str) -> None:
        for fact_id in list(self._client.smembers(self._index_key(business_line))):
            if not self._client.exists(self._fact_key(fact_id)):
                self._client.srem(self._index_key(business_line), fact_id)
                self._client.srem(self._all_index_key(), fact_id)
                self._client.zrem(self._lru_key(business_line), fact_id)

    def search_facts(self, query: str, *, limit: int = 5) -> list[MemoryFact]:
        facts: list[MemoryFact] = []
        for fact_id in self._client.smembers(self._all_index_key()):
            mapping = self._client.hgetall(self._fact_key(fact_id))
            if mapping:
                facts.append(MemoryFact.from_mapping(mapping))
            else:
                self._client.srem(self._all_index_key(), fact_id)
        ranked = _rank_facts(facts, query, limit)
        now = time.time()
        for fact in ranked:
            refreshed = replace(
                fact, last_used_at=_now_iso(), last_used_ts=now
            )
            self._client.hset(
                self._fact_key(fact.fact_id), mapping=refreshed.to_mapping()
            )
            self._client.zadd(
                self._lru_key(fact.business_line), {fact.fact_id: now}
            )
            self._update_fact_ttl(fact.fact_id)
        return ranked

    def _update_fact_ttl(self, fact_id: str) -> None:
        self._client.expire(self._fact_key(fact_id), default_fact_ttl_seconds())

    def list_facts(self, business_line: str | None = None) -> list[MemoryFact]:
        if business_line is None:
            fact_ids = list(self._client.smembers(self._all_index_key()))
        else:
            fact_ids = list(self._client.smembers(self._index_key(business_line)))
        facts: list[MemoryFact] = []
        for fact_id in fact_ids:
            mapping = self._client.hgetall(self._fact_key(fact_id))
            if mapping:
                facts.append(MemoryFact.from_mapping(mapping))
        return facts

    def get_pending(self, conversation_id: str) -> PendingProposal | None:
        mapping = self._client.hgetall(self._pending_key(conversation_id))
        if not mapping:
            return None
        return PendingProposal.from_mapping(mapping)

    def set_pending(
        self, proposal: PendingProposal, ttl_seconds: int | None = None
    ) -> None:
        ttl = (
            ttl_seconds
            if ttl_seconds is not None
            else default_pending_ttl_seconds()
        )
        key = self._pending_key(proposal.conversation_id)
        self._client.hset(key, mapping=proposal.to_mapping())
        self._client.expire(key, ttl)

    def clear_pending(self, conversation_id: str) -> None:
        self._client.delete(self._pending_key(conversation_id))

    def append_audit(self, entry: MemoryAuditEntry) -> None:
        key = self._audit_key()
        self._client.lpush(key, json.dumps(entry.to_dict(), ensure_ascii=False))
        self._client.ltrim(key, 0, max(default_audit_limit() - 1, 0))

    def list_audit(
        self, conversation_id: str | None = None, limit: int = 100
    ) -> list[MemoryAuditEntry]:
        entries: list[MemoryAuditEntry] = []
        for raw in self._client.lrange(self._audit_key(), 0, max(limit * 4, limit) - 1):
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            entry = MemoryAuditEntry.from_dict(payload)
            if conversation_id is not None and entry.conversation_id != conversation_id:
                continue
            entries.append(entry)
            if len(entries) >= limit:
                break
        return entries

    def clear(self) -> None:
        keys = list(self._client.scan_iter(match=f"{self._prefix}:*"))
        if keys:
            self._client.delete(*keys)

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()


def _now_iso() -> str:
    from .models import utc_now_iso

    return utc_now_iso()


_store: MemoryStore | None = None
_store_lock = threading.Lock()


def _selected_backend() -> str:
    backend = (os.getenv(MEMORY_BACKEND_ENV) or "auto").strip().lower()
    if backend in {"memory", "inmemory", "local"}:
        return "memory"
    if backend == "redis":
        return "redis"
    return "redis" if os.getenv(REDIS_URL_ENV) else "memory"


def get_memory_store() -> MemoryStore:
    """Return the process-wide memory store, creating it on first use."""

    global _store
    with _store_lock:
        if _store is not None:
            return _store

        backend = _selected_backend()
        url = os.getenv(REDIS_URL_ENV)
        if backend == "redis" and url:
            try:
                store = RedisMemoryStore(url)
                store.ping()
                _store = store
                return _store
            except Exception as error:  # noqa: BLE001 - fall back honestly
                logger.warning(
                    "memory: Redis unavailable (%s); using in-memory store", error
                )
        _store = InMemoryMemoryStore()
        return _store


def reset_memory_store() -> None:
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
        _store = None


def close_memory_store() -> None:
    reset_memory_store()
