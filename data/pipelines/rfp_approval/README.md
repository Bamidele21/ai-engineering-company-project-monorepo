# RFP approval and completion pipeline (`rfp_approval`)

Dedicated LangGraph workflow for Milestone 9, Part 3. It consumes Part 2's
`rfp_response.handoff.v1`, runs deterministic BRIEFING arbitration, pauses each
active department on a real human approval, regenerates rejected sections
through the Part 2 generator/evaluators with a capped loop, and consolidates
only all-approved sections into the final proposal.

The package is **database- and transport-free**: the backend runner
(`backrooms/services/rfp/runner.py`) owns the Postgres checkpointer, Celery,
task/trace/decision persistence, and ticket statuses.

## Graphs

```
Parent: nexova_rfp_approval
START -> prepare
prepare --Send (one per active department)--> department_branch x N -> finalize_document -> END

Branch: nexova_rfp_approval_branch
START -> arbitrate
arbitrate --clear--> await_approval
          --conflict, revisions remain--> revise_section -> arbitrate
          --cap reached--> record_needs_review -> END
await_approval --approve--> record_approved -> END
               --reject/request_changes, revisions remain--> revise_section -> arbitrate
               --cap reached--> record_needs_review -> END
```

- The parent fans out to one **compiled branch subgraph per department**. This is
  required: a flat parent loop loses the `Send` payload and lets concurrent
  branches collide on scalar state.
- `await_approval` calls `interrupt(payload)` before any state write or side
  effect; LangGraph re-executes a node from the start on resume.
- Multiple pending interrupts resume independently with
  `Command(resume={interrupt_id: decision})`. Approving department B leaves A's
  interrupt untouched; a revision creates a new interrupt id for that branch.
- `finalize_document` is a static join barrier. It runs once after every branch
  ends and only emits a document when every active department is approved and
  the final BRIEFING compliance check passes.

## Arbitration (deterministic, no LLM voting)

| Trigger | Detection | Affected | Resolution |
|---|---|---|---|
| `currency-mismatch` | Currency tokens vs `client_hq`/metadata currency; cross-section disagreement | Wrong-currency sections | Rewrite to HQ currency; unresolved after cap → rejected. Arbiter: Marcos Ibáñez |
| `support-sla-missing` | Active `soporte` with `response_sla_hours != 24` or compliance violation | `soporte` | Block approval; add the mandatory 24h SLA (and revise headcount if infeasible); unresolved → needs human review. Arbiter: Roberto Díaz |
| `ttc-vs-training-window` | Selection TTC vs extracted training start/duration; executive-search TTC < 15 business days | `seleccion` / `capacitacion` | Sequence deliveries; force request changes; unresolved → needs human review. Arbiter: Marcos Ibáñez |

Arbitration inputs come from the persisted Part 2 `commitments` plus
deterministic text extraction. Missing figures become open questions, never
invented conflicts.

## Statuses

| Status | Meaning |
|---|---|
| `waiting_for_approval` | At least one department interrupt is pending |
| `done` | Every active department approved and the final document is stored |
| `needs_human_review` | Revision cap reached or final compliance failed; no document |
| `failed` | Operational failure; retryable from the preserved handoff |

Run states (`rfp_approval_runs.state`): `queued`, `running`,
`awaiting_approval`, `resuming`, `succeeded`, `needs_review`, `failed`.

## Checkpoints

- Thread id: `rfp-{ticket_id}:approval:{approval_run_id}`.
- Production: `PostgresSaver` with psycopg3 and
  `prepare_threshold=None` (Supabase transaction pooler).
- Tests/E2E: `MemorySaver` (never production).
- `RFP_APPROVAL_CHECKPOINT_URL` can override the checkpointer URL; otherwise
  `DATABASE_URL`/`SUPABASE_URL` is used with the SQLAlchemy driver suffix
  removed. If the pooler rejects the setup DDL, point this variable at a
  direct/session connection.

## Traceability

Every node appends `{event_id, node, agent, department_id, revision, input,
output, timestamp, status}` to the state trace. Interrupts add stable
`interrupt:<id>` wait events. The runner persists the trace on every invocation
and the ticket detail exposes it in execution order.

## Settings

| Env var | Default | Purpose |
|---|---|---|
| `RFP_APPROVAL_AUTO_START` | `1` | Start Part 3 after Part 2 persists its handoff |
| `RFP_APPROVAL_MAX_ITERATIONS` | `3` | Human/arbitration-driven revisions per section |
| `RFP_APPROVAL_STALE_AFTER_MINUTES` | `30` | Stale threshold for a running approval job |
| `RFP_APPROVAL_MAX_RUNNER_ATTEMPTS` | `3` | Celery redelivery restart cap |
| `RFP_APPROVAL_DEADLINE_SECONDS` | `1500` | Wall-clock budget |
| `RFP_APPROVAL_MAX_CONCURRENCY` | `3` | Parallel branch limit |
| `RFP_APPROVAL_MIN_FEEDBACK_CHARS` | `3` | Minimum feedback for reject/request changes |
| `RFP_APPROVAL_MAX_FEEDBACK_CHARS` | `2000` | Feedback cap |
| `RFP_APPROVAL_CHECKPOINTER` | derived | `postgres` or `memory` (tests) |
| `RFP_APPROVAL_CHECKPOINT_URL` | `DATABASE_URL` | Postgres saver connection |

## Tests and reproducible E2E

```bash
# Root environment: arbitration, decisions, final document
uv run pytest tests/pipelines/test_rfp_approval_*.py -q

# Backend environment: graph, runner, storage, service, API, Celery
cd backrooms/services
uv run pytest rfp/tests/test_rfp_approval_*.py \
  task_queue/tests/test_rfp_approval_tasks.py \
  Inventory-API/tests/test_rfp_approval_api.py -q

# Full Parts 1 -> 3 with simulated approvals (in-memory SQLite + MemorySaver)
PYTHONPATH="../.." uv run python ../../scripts/run_rfp_approval_e2e.py
```
