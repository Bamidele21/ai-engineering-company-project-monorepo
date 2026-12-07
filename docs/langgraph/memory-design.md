# Nexova Support Agent — Memory Architecture Decision

Milestone 8 · Part 1 · Agent Memory and Self-Improvement

This document records **why the Nexova support agent uses Redis for its
memory and why that choice fits what we need the agent to do**. It is the
architecture rationale for the memory feature; implementation details live in
`support_agent/memory/` and the operating notes in
`docs/langgraph/runbook.md`.

---

## 1. What the agent actually needs to remember

The agent is the existing Nexova support assistant (manager support, CX,
compliance, first-line support) that already answers from the RAG tool and
queries incidents/inventory through the MCP server. Roberto Díaz (Customer
Support Lead) reported that his 30 support agents re-explain the same
escalation procedure every session because the assistant retains nothing
between conversations. The memory must fix that without becoming a dumping
ground.

Per the BRIEFING, only three *kinds* of fact are memorable:

1. **Corrected escalation procedures** — e.g. "payroll tickets for retail
   clients now resolve in 24 hours, not 48."
2. **Recurring client-company preferences** — e.g. a tech outsourced client
   always wants email confirmation before a ticket is closed.
3. **Known helpdesk incident patterns** — e.g. billing tickets from
   finance-sector clients usually escalate straight to Tom Callahan.

Facts are tagged by **business line** — `headhunting`, `support_outsourcing`,
`corporate_training`, `cross_cutting` — because Nexova mixes three distinct
lines and recall must not blur them.

What must **never** enter memory (non-negotiable):

- Candidate personal data from the selection process (résumés, ratings,
  interview notes) — that belongs to the ATS and the candidate RAG system.
- Salary information from active headhunting negotiations.
- One-off corrections with no repeatable pattern that apply to a single ticket.

We additionally refuse to store commercial terms (prices, fees, discounts) in
memory: those are governed by the curated knowledge base and must never be
silently overridden by a conversational "correction".

## 2. Requirements the backend must satisfy

The milestone and the tech-lead ticket impose concrete constraints:

1. **Separate store.** Memory must **not** be written into the company RAG /
   Qdrant `*_knowledge` collections. RAG stays a read-only tool.
2. **Explicit read/write interface**, not implicit "append to the system
   prompt" accumulation.
3. **Bounded growth.** Consolidation, deduplication, expiry, or eviction — the
   store cannot grow without limit.
4. **Selective forgetting.** We must be able to update a fact ("the SLA
   changed") and delete/supersede stale ones; the store must not memorise
   forever.
5. **Explicit confirmation first.** Only facts approved by a classified user
   decision are written. Ambiguity/silence is a discard, never an approval.
6. **One pending proposal per conversation**, with a timeout so an abandoned
   proposal cannot linger.
7. **Auditable.** Every proposal and its outcome (approved/rejected/edited/
   discarded/blocked/expired) is logged with what was proposed, who decided,
   and when.
8. **Low latency, tiny footprint.** The corpus of approved facts is small
   (tens, not millions) and must be cheap to read on every turn.
9. **Operable in the existing stack.** Spain + Miami operation; the local
   Compose stack already runs the agent inside `inventory-api`.

## 3. Decision: Redis (episodic key-value store)

The agent's memory is **episodic, keyed, and small**. It is looked up by
conversation and by business-line/kind, updated in place when a fact is
corrected, and expires on a schedule. That is exactly the workload a key-value
store with native TTLs is built for, and Redis is already part of the Nexova
Compose stack (`redis:7-alpine`, used as the Celery broker).

### Why Redis fits each requirement

| Requirement | How Redis satisfies it |
|---|---|
| Separate from company knowledge | Dedicated `nexova:mem:*` namespace; no code path touches the Qdrant `*_knowledge` collection. |
| Explicit interface | A single `MemoryStore` protocol (`get/set pending`, `add_fact`, `search_facts`, `append_audit`, `consolidate`) backed by hashes and sets — no prompt stuffing. |
| Bounded growth | Native key **TTL** for facts and pending proposals; per-business-line **sets** make cap enforcement and LRU eviction straightforward. |
| Selective forgetting | Facts are individual keys; a correction **supersedes** the existing key (version bump) instead of appending, and expiry removes stale facts automatically. |
| Confirmation first | Pending proposals live in a TTL'd key that only the approval path can promote into a fact. |
| One pending per conversation | A single `nexova:mem:pending:{conversation_id}` key, atomically written, naturally enforces the invariant. |
| Auditable | An append-only Redis list/stream records every proposal and decision; it survives restarts and is easy to export for evidence. |
| Low latency | Sub-millisecond reads on a store that lives beside the API on the Compose network; the whole approved set is tiny. |
| Existing stack | Redis and the Python `redis` client are already dependencies — no new service and no `uv.lock` change. |

### Data shape (summary)

```
nexova:mem:fact:{fact_id}                 hash  kind, business_line, text,
                                                normalized_key, version,
                                                created_at, updated_at,
                                                last_used_at, author_user_id,
                                                source_conversation_id, source_run_id
nexova:mem:pending:{conversation_id}      hash  proposal_id, kind, business_line,
                                                text, originating_message,
                                                proposed_at, user_id   (TTL)
nexova:mem:key:{business_line}:{kind}:{norm}     dedupe/supersede shortcut
nexova:mem:index:{business_line}          set   fact_ids for cap/consolidation
nexova:mem:lru:{business_line}            zset  last_used scores for eviction
nexova:mem:audit                          list  append-only decision log
```

A small `InMemoryMemoryStore` implements the same protocol for hermetic tests
and for host-run capture when Redis is not running; production uses the Redis
store whenever `REDIS_URL` is configured. The in-memory store is deliberately
**not** the production default, because it does not survive a restart.

### Consolidation and cleanup policy

- **Dedupe/supersede:** a repeated or corrected fact with the same
  `(business_line, kind, normalized_key)` updates the existing record and bumps
  its version rather than adding a duplicate.
- **Capacity:** each business line keeps at most N facts (configurable); when
  exceeded, the least-recently-used fact is evicted using the `lru` zset.
- **Expiry:** facts carry a TTL (default ~90 days, refreshed when used) so
  outdated procedures fade out; pending proposals expire after ~24 hours and
  are recorded as `discarded` by default.
- **Why:** this matches the real-world need — procedures change and must be
  replaceable — while keeping recall precise and preventing raw accumulation
  from degrading it.

## 4. Alternatives considered and ruled out

- **Vector database (second Qdrant collection):** the facts are few, keyed,
  and structured; semantic similarity is the wrong retrieval primitive. The
  actual requirement is "this specific procedure changed", which cosine
  similarity cannot express. It also adds indexing/sync overhead and risks
  confusion with the curated knowledge store the milestone explicitly protects.
- **Knowledge graph:** useful when explicit dependency/hierarchy relationships
  drive retrieval. Nexova's memory is flat, small, and business-line-tagged;
  a graph is over-engineering with no matching query.
- **Fine-tuning / parametric memory:** expensive, slow to update, and offers no
  way to selectively forget or audit individual facts — directly contrary to
  the "updatable, auditable, forgettable" requirement.
- **SQLite:** viable and already used for checkpoints, but TTL, atomic pending
  handling, and append-only audit are hand-rolled, and it is less of an
  "episodic KV" fit. Redis gives these natively and is already deployed.
- **JSON file:** simplest, but no safe concurrency, no TTL, and a weak
  production story for a 30-agent deployment.
- **System-prompt accumulation:** explicitly rejected — it is unbounded,
  unauditable, and impossible to selectively edit or forget.

## 5. Safety: what stops memory from going wrong

- **Approval-gated writes:** the self-evaluation step only *proposes*; a
  separate structured classifier decides `approve/reject/edit/unrelated/
  ambiguous`, and ambiguous defaults to discard. No write without a decision.
- **Guard layer:** proposals are validated against the BRIEFING denylist
  (candidate PII, salary/negotiation, commercial pricing, one-off cues) and the
  allowed kind/business-line set before they can even be proposed. Blocked
  proposals are logged, never stored.
- **Poisoning defence:** memory is supplementary context, never authoritative
  over the RAG system prompt's non-negotiable rules (it cannot change the 22%
  headhunting-fee floor or invent prices); every fact carries provenance
  (user, conversation, run, timestamp); dedupe/supersede and caps prevent
  contradictory accumulation.
- **Separate namespace:** memory writes target only `nexova:mem:*`, so RAG
  retrieval evals and any knowledge-poisoning controls are untouched.

## 6. Language

Nexova operates between Spain and Miami. **English is the base language** for
proposals and confirmations; the structured decision classifier handles
English and Spanish, with a deterministic yes/no fallback only for unambiguous
phrasing. Ambiguous non-English replies are treated as discards, consistent
with the "never assume approval" rule.

## 7. Trade-offs and risks

- **Redis availability:** a Redis outage would disable persistent memory.
  Mitigation: the store falls back to an in-memory implementation with a
  logged warning (non-persistent) so the agent keeps working; production
  evidence runs use the real Redis service.
- **Extra model call:** self-evaluation is one bounded structured call per
  eligible interaction. It is skipped for blank/invalid input and safe errors,
  and can be disabled via configuration for tests and offline runs.
- **Structured-output reliability:** malformed model output never becomes a
  proposal — strict parsing plus a safe "no proposal / discard" default.
- **Approximate consolidation:** LRU + TTL is a pragmatic policy, not a
  semantic summariser; this is acceptable for a small, human-approved fact set
  and is documented rather than hidden.

## 8. Non-goals

- Not a multi-agent architecture. Self-evaluation is one extra node on the
  **same** LangGraph agent (structured output field), as the ticket requires.
- Not a replacement for the candidate RAG system or the company knowledge
  base; memory is a separate, approved, auditable episodic store.
- No production core-memory governance workflow (modification-request tickets)
  in this milestone — omitted on purpose per the context, so the flow is
  proposal → user confirmation → write/consolidate directly.
