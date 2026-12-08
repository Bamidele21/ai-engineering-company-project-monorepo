# RFP response generation & evaluation — design (Milestone 9, Part 2)

## Scope

Part 2 consumes the `rfp_intake.handoff.v1` persisted by Part 1, drafts one
pricing-proposal section per active department, runs readability, relevance, and
compliance evaluation in parallel, and loops failed sections back to their
generator with concrete feedback. It stops at the Part 3 handoff: approvals and
the final document belong to Part 3.

The raw PDF/Markdown is never re-read. Part 2 persists drafts, evaluations, run
state, and the `rfp_response.handoff.v1` snapshot in PostgreSQL.

## Component boundaries

| Layer | Location | Responsibility |
|---|---|---|
| HTTP | `backrooms/services/rfp/router.py`, `schemas.py` | `POST /rfp/tickets/{id}/response`, polling, response detail |
| Persistence | `backrooms/services/rfp/models.py`, `storage.py`, `service.py` | `rfp_response_runs`, per-section drafts/evaluations, status transitions, handoff snapshot |
| Orchestration | `backrooms/services/rfp/runner.py`, `progress.py` | Loads the intake handoff, runs the graph, persists progress, sets terminal status |
| Agent pipeline | `data/pipelines/rfp_response/` | Dedicated `nexova_rfp_response` graph: generators, evaluators, retry loop |
| Async | `backrooms/services/task_queue/rfp_tasks.py`, `dispatch.py` | `nexova.generate_rfp_response` Celery task |
| UI | `uis/backoffice/app/rfp/`, `components/rfp/`, `lib/rfp.ts` | Generate/retry action, drafts, evaluation badges, provisional state |

The dependency direction remains `services -> data` only; the pipeline never
imports backend services or touches the database. The backend injects a progress
callback so the ticket reflects generation/evaluation progress in real time.

## Run model and status truthfulness

Part 2 adds a `rfp_response_runs` row per generation attempt. Multiple runs are
retained for audit and re-runs. The run state (`queued`, `running`, `succeeded`,
`needs_review`, `failed`) is authoritative; ticket status alone cannot
distinguish a running `under_evaluation` from a completed one.

| Situation | Ticket status | Run state | API `response_state` |
|---|---|---|---|
| Intake still running | `analyzing` | none | `pending_intake` |
| Intake complete, no response run yet (auto-start window or manual mode) | `intake_complete` | none | `not_started` |
| Generators/evaluators running | `drafting` / `under_evaluation` | `queued`/`running` | `running` |
| All sections passed | `under_evaluation` | `succeeded` | `complete` |
| At least one section exhausted | `needs_human_review` | `needs_review` | `needs_human_review` |
| Operational failure | `failed` | `failed` | `failed` |

Allowed ticket transitions:

```
intake_complete -> drafting
drafting        -> under_evaluation | needs_human_review | failed
under_evaluation-> drafting | needs_human_review | failed
needs_human_review -> drafting
failed          -> drafting (only with a valid intake handoff)
```

A business result (`needs_human_review`) is never downgraded by a late
operational error. `failed -> drafting` is only allowed when the intake handoff
exists; an intake failure has no handoff and uses the Part 1 reprocess path.

## Generator-evaluator loop

- `prepare` validates the handoff and fans out one section subgraph per active
  department via LangGraph `Send`.
- A section subgraph runs `generate -> 3 parallel evaluators -> aggregate`.
  Evaluators write distinct state channels with the attempt number; `aggregate`
  rejects stale results.
- If a section fails and attempts remain, only that subgraph retries its
  generator with `feedback_for_generator`. Passing sections are untouched, so a
  failing department cannot block another department.
- If the limit is reached, the section keeps the last draft and `EvaluationResult`,
  is marked `needs_human_review`, and the parent graph still includes it in the
  result.
- An unusable relevance verdict (`evaluator_error`) sends the section to human
  review without retrying the generator; retrying generation cannot fix an
  evaluator outage.
- Generator/relevance transport errors and malformed generator output after the
  JSON repair retry are operational failures (`failed`), preserving partial
  drafts for audit.

Default limit: `RFP_RESPONSE_MAX_ITERATIONS=3` (one initial attempt + two
retries). The pipeline deadline is 1500 s, below the Celery soft/hard limits
(1740 s / 1800 s).

## Evaluation

`EvaluationResult` (persisted in `rfp_department_sections.evaluation_results`):

```
section_id / department_id / attempt / max_attempts
readability { pass, score, details }        # py-readability-metrics + proxies
relevance   { pass, missing_aspects[] }     # deterministic coverage + LLM review
compliance  { pass, rule_ids[], violations[], commitments }
overall_pass
feedback_for_generator                     # concrete, rule-anchored
```

### Readability

Deterministic: minimum word count (80) and average sentence length (25). For
English sections (or when the language is unknown), Flesch Reading Ease >= 40
and Flesch-Kincaid grade <= 14 are also required. Flesch formulas are
English-language only, so for a non-English section (`metadata.language`, e.g.
`es`) they are reported for information but the pass/fail decision uses the
language-neutral proxies. If NLTK metrics are unavailable, the deterministic
proxies decide; a missing library cannot block a ticket.

### Relevance

Deterministic department-coverage checks run first; the LLM review is additive
and cannot remove deterministic failures. An honest "to be confirmed" statement
with an open question counts as addressed; silently missing aspects fail. The
evaluator sees only its own section, the Part 1 key aspects/open questions, and
the shared metadata — never the whole proposal.

### Compliance (RPF-BRIEFING §5 + §2.3)

| Rule id | Pass criteria |
|---|---|
| `satisfaction-guarantee-90d` | A sentence contains "90-day" + satisfaction/guarantee |
| `currency-by-hq` | EUR for Spain / USD for Miami; no wrong-currency or unpriced price line |
| `exec-search-min-15-business-days` | No explicit time-to-close below 15 business days for executive search |
| `support-24h-response-sla` | A sentence contains "24-hour" + response/SLA; "24/7" alone fails |
| `anonymized-client-references` | No configured/current client name used as a reference; sector wording is allowed |
| `volumes-traceable-to-rfp` | Volume figures (roles/agents/participants) trace to the handoff |

`rule_ids` lists the applicable rules checked; `violations` lists failures with
a rule id and message. Feedback is ordered compliance -> relevance ->
readability, names the rule/aspect, and gives a concrete fix. The volume rule
ignores legitimate pricing-tier wording ("up to 15 people"), and the currency
rule ignores price-basis sentences whose only numbers are volume figures.

## Knowledge-base grounding and business gaps

Generators may retrieve Qdrant `nexova_knowledge` snippets per department and
receive them as untrusted reference data. Retrieval is optional: a disabled,
empty, or failing Qdrant call returns no references and never fails a ticket.

The KB has two important gaps versus the BRIEFING: it has no 90-day satisfaction
guarantee and no 24-hour support response SLA, and its training/support prices
are USD-only. Therefore:

- The 90-day guarantee and 24-hour SLA are fixed prompt clauses and deterministic
  compliance checks, independent of the KB.
- KB amounts are quoted only when their currency matches `metadata.currency`.
  For Spain, the generator explains the pricing basis and marks amounts "to be
  confirmed in EUR by Sales/Finance"; it never converts currencies or invents an
  FX rate. Honest deferral is treated as addressing the pricing aspect.
- The current-client denylist is configured with
  `RFP_RESPONSE_CLIENT_DENYLIST` (or `RFP_CURRENT_CLIENT_NAMES`). The heuristic
  warns on named client references but only the configured list is authoritative;
  the generator is also instructed never to name third-party clients.

## Persistence and operations

- `rfp_department_sections.draft_content` and `evaluation_results` (reserved in
  Part 1) hold the latest draft/evaluation plus iteration/history metadata.
- `rfp_response_runs` holds run state, phase, attempt count, error, and the
  immutable `rfp_response.handoff.v1` snapshot. `create_all(checkfirst=True)`
  creates it on API/worker startup; no ALTER migration is required.
- The progress sink uses short sessions and a lock; progress failures are logged
  and ignored because final persistence is authoritative. It ignores events once
  the run is terminal, so a zombie worker cannot overwrite a finished result.
- A SIGKILL leaves the run `running`; `is_stale` uses
  `RFP_RESPONSE_STALE_AFTER_MINUTES` (30). `POST /response` supersedes a stale
  run and starts a new one. Celery redelivery restarts an active run from
  scratch, bounded by `RFP_RESPONSE_MAX_RUNNER_ATTEMPTS`.
- `POST /rfp/tickets/{id}/response` returns 202, 409 while a run is active or
  the ticket state is invalid, 404 for an unknown ticket, and 503 when enqueue
  fails (run/ticket marked `failed`, intake handoff preserved).
- No second HTTP service, no new dependencies, and no `.env` edits.

## Verification

See `data/pipelines/rfp_response/README.md` for commands. The briefing samples
map to:

- `nexova-request-1.pdf` -> `seleccion` + `capacitacion`, EUR, 5 roles / 40
  participants; drafts include the 90-day guarantee and >=15-business-day TTC.
- `nexova-request-2.pdf` -> `soporte`, USD, 12 agents / 24/7, explicit 24-hour
  response SLA.
- `nexova-request-3.pdf` -> `discarded`; no response run is created.

A deterministic failing example (Spain + USD + 10 business days) is covered by
`tests/pipelines/test_rfp_response_compliance.py`.
