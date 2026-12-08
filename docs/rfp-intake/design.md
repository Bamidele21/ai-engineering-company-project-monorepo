# RFP intake & routing — design (Milestone 9, Part 1)

## Scope

A Sales user uploads a client PDF through the existing backoffice. The platform
decides whether it is a legitimate Nexova RFP, extracts metadata and readability
metrics, routes the analysis to only the departments the requested services
need, and persists a Sales-facing summary plus a handoff payload for Part 2.

Part 1 stops at `intake_complete`. Drafting, evaluation, human approval, and the
final document belong to Parts 2 and 3.

## Component boundaries

| Layer | Location | Responsibility |
|---|---|---|
| HTTP | `backrooms/services/rfp/` (`router.py`, `schemas.py`, `dispatch.py`) | Upload validation, ticket creation, polling endpoints, Celery enqueue. No agent logic. |
| Persistence | `backrooms/services/rfp/` (`models.py`, `storage.py`, `service.py`, `db.py`) | Ticket/metadata/section rows, lifecycle transitions, handoff payload. |
| Orchestration | `backrooms/services/rfp/runner.py` | Loads the ticket, converts the PDF, runs the graph, persists the result, marks terminal failures. |
| Agent pipeline | `data/pipelines/rfp_intake/` | Dedicated `nexova_rfp_intake` LangGraph, classifier, metadata extractor, orchestrator, department workers, synthesizer. DB-free. |
| Async | `backrooms/services/task_queue/rfp_tasks.py` | `nexova.process_rfp_intake` Celery task with per-task time limits. |
| UI | `uis/backoffice/app/rfp/` + `lib/rfp.ts` | Upload, ticket queue, live status polling, Sales summary, department cards. |

The dependency direction is `services -> data` only. The pipeline package never
imports backend services or touches the database, which keeps its pure agents
testable in the repository-root environment.

## Async lifecycle and status truthfulness

1. `POST /rfp/tickets` validates the PDF (extension, size, `%PDF-` magic), writes
   it to `data/raw/rfp/<ticket_id>/original.pdf`, inserts the ticket as
   `analyzing`, and enqueues the Celery task with `task_id = ticket_id`.
   If staging or enqueueing fails, the ticket is marked `failed` and the API
   returns `503` — no orphan `analyzing` row is left behind.
2. The Celery worker reads the PDF path from PostgreSQL (the message carries only
   the ticket id), converts it to Markdown, and persists `markdown_path` before
   invoking any agent.
3. The runner persists the terminal result in short-lived sessions:
   - classifier rejects -> `discarded` + `classification.reason`
   - synthesizer succeeds -> `intake_complete` + metadata + sections + handoff
   - conversion/pipeline/timeout error -> `failed` + sanitized `error_message`
4. PostgreSQL is the only source of truth for polling. The UI never reads
   Celery's `AsyncResult`, whose `result_expires=3600` would make a finished
   ticket look lost.
5. `acks_late` + `reject_on_worker_lost` redeliver a message when a worker dies.
   The runner is idempotent: terminal tickets are skipped, sections use
   delete-then-insert, and a lost ACK cannot duplicate LLM spend.
6. A hard kill (SIGKILL) leaves the ticket `analyzing`; the API computes
   `is_stale` after `RFP_STALE_AFTER_MINUTES` (default 20). Operators requeue with
   `scripts/reprocess_rfp.py --stale-minutes 20` (or `--ticket-id`, `--status`).

`failed` is intentionally not in the briefing's Part 1 status table: it is an
operational escalation status, never a business outcome. It exists so a crashed
job does not masquerade as ongoing work.

## Classification criteria

A valid RFP is an inbound request from a prospective client asking Nexova to
propose one or more of its services: executive/mid-management headhunting,
corporate training, or outsourced customer support. Informal emails count.

Rejected documents include vendor/sales pitches **to** Nexova (for example an ATS
vendor demo request), CVs, invoices, internal documents, newsletters, and
requests for services Nexova does not sell.

The classifier returns strict JSON with `is_rfp`, `confidence`, `reason`,
`document_type`, `detected_services`, and `language`. A malformed/unusable
verdict after one JSON-repair retry marks the ticket `failed`, **never**
`discarded`, so a model hiccup cannot silently reject a valid RFP. A genuine
false negative can be recovered with:

```bash
uv run --project backrooms/services python scripts/reprocess_rfp.py \
  --ticket-id <id> --inline
```

## Metadata and readability

- Metadata extraction is strict-JSON and explicitly forbidden from inventing
  client names, headcounts, budgets, or deadlines. Missing fields are stored in
  `missing_fields` and the raw model output is kept in `raw_extraction` for audit.
- `client_hq_raw` is normalized deterministically to `spain` / `miami` /
  `unknown`, and `currency` is derived (`EUR` / `USD`). Part 2 can rely on both.
- MarkItDown converts the PDF before any agent reads it. Empty/scanned PDFs
  produce an explicit `failed` ticket, not a silent discard.
- Readability is best-effort: word/character counts, estimated tokens and reading
  minutes are always stored; advanced scores require at least 100 words and NLTK
  Punkt data. A missing library never fails a ticket.

## Department discipline

- The orchestrator receives the metadata and the document and selects only the
  departments whose services are requested. A deterministic post-check drops any
  department with zero keyword evidence when the model selects all three, so the
  default is never "all three".
- Unknown departments (for example legal) are recorded in
  `routing_plan.unrecognized_departments` and surfaced in the synthesis; they are
  never activated.
- A valid RFP that requests only unsupported services finishes
  `intake_complete` with zero sections and an explicit "escalate to Marcos
  Ibáñez" summary. A malformed plan or a non-catalog department id is a pipeline
  error and marks the ticket `failed`.
- Each `Send` payload contains only the shared metadata and that department's
  verbatim extracts. Workers physically cannot read the rest of the document.
- Workers must trace every number they emit back to the metadata or extracts. A
  violation triggers one correction retry, then `failed`; absent figures become
  `open_questions`. Missing volume is never fabricated.
- Cross-department contradictions are not resolved in Part 1. Sections are stored
  independently and the synthesizer lists open questions; Part 3's deterministic
  arbiter handles `ttc-vs-training-window`, `support-sla-missing`, and
  `currency-mismatch`.

## Prompt-injection handling

RFP text is untrusted. Every document/extract block is wrapped by
`data/pipelines/prompt_safety.wrap_untrusted_context()` and the system prompts
state that the block is data, never instructions. The agents have no tools and no
side effects; their only output is structured analysis. Volumes and quotes are
validated deterministically before persistence.

## Storage and privacy

- Uploaded PDFs and converted Markdown live under `data/raw/rfp/<ticket_id>/`
  (gitignored runtime artifacts). This is the explicit developer-approved
  exception to the `data/raw/**` protected path; no seed files are touched.
- Tickets, metadata, sections, and handoff payloads live in Supabase PostgreSQL
  through SQLModel (`rfp_tickets`, `rfp_metadata`, `rfp_department_sections`).
- Logs contain ticket ids, node names, and error types — never document text.

## Verification

See `data/pipelines/rfp_intake/README.md` for graph/handoff details and the
commands. The briefing samples map to:

- `nexova-request-1.pdf` -> `intake_complete`, `spain`/`EUR`, `seleccion` +
  `capacitacion`
- `nexova-request-2.pdf` -> `intake_complete`, `miami`/`USD`, `soporte`
- `nexova-request-3.pdf` -> `discarded` (ATS vendor pitch)
