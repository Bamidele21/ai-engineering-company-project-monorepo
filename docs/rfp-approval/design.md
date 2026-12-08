# RFP approval and completion — design (Milestone 9, Part 3)

## Scope

Part 3 adds the human sign-off and document-completion stretch to the same
ticket opened in Part 1 and drafted/evaluated in Part 2:

- one real approval pause per active department;
- branch-scoped pauses, so one department's wait does not block another;
- a durable Postgres checkpointer and an explicit resume path;
- deterministic BRIEFING arbitration with a capped revision loop;
- per-node traceability and a final document generated only after all active
  departments approve.

## Data flow

1. Part 2 persists `rfp_response.handoff.v1` in `rfp_response_runs`.
2. `service.start_approval_run` copies the handoff into
   `rfp_approval_runs.handoff_payload`, enriches each department with Part 1
   `key_aspects`/`relevant_extracts`/`section_row_id`, and clears previous Part 3
   state. It does not move the ticket to `waiting_for_approval`; the runner does
   that only when it observes real pending interrupts.
3. The Celery worker invokes `nexova_rfp_approval` with a Postgres checkpoint
   thread `rfp-{ticket_id}:approval:{approval_run_id}`.
4. Each department branch runs deterministic arbitration and then calls
   `interrupt()` with the draft/evaluation/arbitration payload. The runner reads
   `graph.get_state(config).tasks[*].interrupts`, stores the stable interrupt id
   and payload in `rfp_approval_tasks`, and marks the ticket
   `waiting_for_approval`.
5. The owner approves/rejects/requests changes through
   `POST /rfp/tickets/{id}/approvals/{department_id}`. The API persists an audit
   decision and claims the run (`active_resume_decision_id`) before enqueueing a
   worker resume. The resume invokes
   `Command(resume={interrupt_id: decision})` on the same thread.
6. Approve ends that branch. Reject/request-changes regenerates the section
   through the Part 2 generator/evaluators with the feedback, re-runs
   arbitration, and re-interrupts with a new interrupt id. The revision cap is
   `RFP_APPROVAL_MAX_ITERATIONS`; exhaustion records `needs_human_review` and
   stops.
7. `finalize_document` is a static join. It runs once after every branch ends,
   requires all active departments to be approved, re-validates BRIEFING §5, and
   returns the final document. The runner stores it in `rfp_final_documents` and
   moves the ticket to `done`.

## Why a branch subgraph

A spike against the installed LangGraph 1.2.25 showed that a flat parent-graph
loop over `Send("await_approval", payload)` loses the payload after routing and
lets concurrent branches overwrite scalar state. Each branch is therefore a
compiled `nexova_rfp_approval_branch` subgraph with its own `BranchState`.
Multiple branch interrupts coexist; a resume map targets one interrupt id and
leaves the others pending. A revision produces a new id, so the runner always
re-reads pending interrupts after each invocation.

## Checkpoint identity and durability

- Thread: `rfp-{ticket_id}:approval:{approval_run_id}`. The run suffix prevents
  a retry from reusing an old checkpoint; concurrent tickets never share.
- Production saver: `langgraph-checkpoint-postgres` + psycopg3,
  `autocommit=True`, `row_factory=dict_row`, `prepare_threshold=None` (Supabase
  transaction pooler). `setup()` runs once per worker process and startup does
  not block if it fails.
- `RFP_APPROVAL_CHECKPOINT_URL` overrides the URL; a direct/session connection
  can be supplied if the pooler rejects the setup DDL.
- Tests and the offline E2E inject `MemorySaver`.

## Arbitration

The arbitration node compares structured state, not prose opinions:

- **currency-mismatch** — currency tokens per draft vs the HQ-derived expected
  currency, plus cross-section disagreement. Resolution: rewrite to HQ currency;
  unresolved after the cap is rejected. Arbiter: Marcos Ibáñez.
- **support-sla-missing** — active `soporte` with no 24h SLA commitment or a
  compliance violation. Resolution: block approval and require the mandatory
  clause; unresolved after the cap is needs-human-review. Arbiter: Roberto Díaz
  (Marcos if staffing contradictions emerge).
- **ttc-vs-training-window** — selection TTC vs an extracted training start or
  duration; executive-search TTC below 15 business days. Resolution: sequence
  deliveries and force request changes; unresolved after the cap is
  needs-human-review. Arbiter: Marcos Ibáñez.

Missing figures become open questions; no conflict is invented. Cross-branch
freshness is bounded: branches use the frozen section snapshot, and the final
document re-validates the aggregate before storing it.

## Statuses

| Ticket status | When |
|---|---|
| `waiting_for_approval` | At least one department interrupt is pending |
| `done` | All active departments approved and the final document is stored |
| `needs_human_review` | Cap reached or final compliance failed; no document |
| `failed` | Operational failure; retry from the preserved handoff |

Run state (`rfp_approval_runs.state`): `queued`, `running`,
`awaiting_approval`, `resuming`, `succeeded`, `needs_review`, `failed`.
`approval_state` is derived from the latest run row, like Part 2's
`response_state`.

## Approval authorization

TinyDB users carry `department_ids` and `is_arbiter`. An admin assigns them via
`GET/PUT /users/{id}/approval-access` and the backoffice **Approval access**
page. The decision endpoint requires the authenticated user to be assigned to
the section's department; the arbiter flag allows a fixed-arbiter override. The
audit row stores the user id, name/email, action, feedback, revision round,
trigger ids, interrupt id, and timestamp. Seed the BRIEFING identities with
`scripts/seed_rfp_approvers.py` (never commit generated passwords).

## Traceability

Each node appends `{event_id, node, agent, department_id, revision, input,
output, timestamp, status}`. The reducer dedupes by `event_id` so a replayed
interrupt cannot double-log. The runner persists the trace on every invocation,
adds `interrupt:<id>` wait events for pending tasks, and the ticket detail
returns it in execution order.

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/rfp/tickets/{id}/approval` | Start/retry Part 3; 202 |
| `POST` | `/rfp/tickets/{id}/approvals/{department_id}` | Approve/reject/request changes; 202 |
| `GET` | `/rfp/tickets/{id}` | Adds approval tasks, arbitration, trace, final document, and current-user permissions |
| `GET` | `/rfp/tickets/{id}/final-document` | Stored final proposal; 404 until available |
| `GET/PUT` | `/users/approval-access`, `/users/{id}/approval-access` | Admin assignment |

The decision endpoint is the explicit resume entry point. It never invokes the
graph in the HTTP process: it writes the decision, claims the run, and enqueues
the Celery resume. A duplicate/stale decision is a 409; invalid action or
missing feedback is a 422.

## UI

The backoffice RFP detail gains per-department approval cards (status, owner,
revision, arbitration findings, draft/evaluation, feedback controls), a trace
timeline, and a final-document panel with download. `waiting_for_approval`
keeps polling; `done` is terminal. The **Approval access** page (`/admin/approvers`)
lets an admin assign departments and the arbiter flag.

## Reproducible E2E

`scripts/run_rfp_approval_e2e.py` runs a full Parts 1→3 chain with a scripted
fake LLM against an in-memory SQLite database and `MemorySaver`:

```bash
cd backrooms/services
PYTHONPATH="../.." uv run python ../../scripts/run_rfp_approval_e2e.py
```

It approves `capacitacion` first while `seleccion` remains interrupted, then
approves `seleccion`, and asserts `intake_complete → under_evaluation →
waiting_for_approval → done`, the EUR final document, the department order, and
the trace. The captured output is in `docs/rfp-approval/evidence/`.

## Known limitations

- Postgres checkpoint setup through Supabase's transaction pooler may require a
  direct/session `RFP_APPROVAL_CHECKPOINT_URL`; the failure is logged and tasks
  fail truthfully.
- Parallel branches do not see each other's live revisions; arbitration uses the
  frozen snapshot and the final aggregate re-check.
- The approver audit uses the authenticated user's email as the display name
  unless a profile name is available; the user id/email are authoritative.
- A retry after the revision cap starts a new approval run; old runs remain for
  audit.
