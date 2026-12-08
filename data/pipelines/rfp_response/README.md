# RFP response generation pipeline (`rfp_response`)

Dedicated LangGraph workflow for Milestone 9, Part 2. It consumes Part 1's
`rfp_intake.handoff.v1`, drafts one proposal section per active department,
evaluates each section in parallel, and loops failed sections back to their
generator with concrete feedback.

The pipeline is **database- and service-free**: the backend runner
(`backrooms/services/rfp/runner.py`) owns persistence and ticket statuses. It
never re-reads the uploaded PDF or Markdown.

## Graph

```
Parent: nexova_rfp_response
START -> prepare
prepare --Send (one per active department)--> section_workflow x N -> collect -> END

Section: nexova_rfp_response_section
START -> start -> generate
generate --Send--> evaluate_readability
                -> evaluate_relevance
                -> evaluate_compliance
evaluate_* -> aggregate
aggregate -> generate   (retry with feedback, while attempts remain)
          -> finalize   (passed / iteration limit reached / evaluator error)
finalize -> END
```

- `prepare` validates the Part 1 handoff, selects only the active departments,
  and optionally retrieves Nexova knowledge-base references per department.
- Each department runs its own section subgraph, so a failing section's retry
  loop cannot block or overwrite another department's section.
- The three evaluators write distinct state channels (`readability`,
  `relevance`, `compliance`) and carry the attempt number; `aggregate` rejects
  stale results.
- A section that exhausts `RFP_RESPONSE_MAX_ITERATIONS` keeps its last draft and
  `EvaluationResult`, is marked `needs_human_review`, and is still included in
  the Part 3 handoff.

## Per-department generators and evaluators

| Department | Generator | Evaluators |
|---|---|---|
| `seleccion` | `generators.generate_seleccion` | readability, relevance, compliance |
| `capacitacion` | `generators.generate_capacitacion` | readability, relevance, compliance |
| `soporte` | `generators.generate_soporte` | readability, relevance, compliance |

- **Readability** is deterministic (`py-readability-metrics` plus word count /
  sentence length proxies). Flesch formulas are applied only to English
  sections; non-English sections use the language-neutral proxies.
- **Relevance** combines deterministic department-coverage checks with one LLM
  review. An unusable relevance verdict is marked `evaluator_error` and the
  section goes to human review; the generator is not retried for an evaluator
  outage.
- **Compliance** is deterministic and maps to `RPF-BRIEFING.md` §5:
  `satisfaction-guarantee-90d`, `currency-by-hq`,
  `exec-search-min-15-business-days`, `support-24h-response-sla`,
  `anonymized-client-references`, and `volumes-traceable-to-rfp`. Pricing-tier
  wording ("up to 15 people") and price-basis sentences whose only numbers are
  volumes are not treated as invented volumes or unpriced amounts.

## EvaluationResult

Persisted in `rfp_department_sections.evaluation_results`:

```json
{
  "section_id": "<ticket_id>:<department_id>",
  "department_id": "soporte",
  "attempt": 2,
  "max_attempts": 3,
  "readability": {"pass": false, "score": 41.2, "details": {"message": "..."}},
  "relevance": {"pass": false, "missing_aspects": ["the response SLA"]},
  "compliance": {
    "pass": false,
    "rule_ids": ["satisfaction-guarantee-90d", "support-24h-response-sla"],
    "violations": [
      {"rule_id": "support-24h-response-sla", "message": "Add the 24-hour response SLA."}
    ],
    "commitments": {"currency": "USD", "response_sla_hours": null}
  },
  "overall_pass": false,
  "feedback_for_generator": "Compliance: ...; Relevance: ...; Readability: ..."
}
```

`rule_ids` means the rules that were applicable/evaluated; `violations` contains
only failures. Extra keys (`review_status`, `iterations`, `open_questions`,
`reference_sources`, `history`) are stored alongside the required shape.

## Statuses

| Status | Meaning |
|---|---|
| `drafting` | Generators are writing sections (also set while a failed section retries) |
| `under_evaluation` | Evaluators are running, or Part 2 finished with every section passing |
| `needs_human_review` | At least one section exhausted the iteration limit; last draft + evaluation retained |
| `failed` | Operational failure (LLM outage, malformed output, deadline, persistence); rerunnable |

A `response_handoff` run row disambiguates "under evaluation is running" from
"Part 2 completed successfully". Part 2 never writes `waiting_for_approval` or
`done`; those belong to Part 3.

## Part 2 → Part 3 handoff (`rfp_response.handoff.v1`)

Stored in `rfp_response_runs.handoff_payload` and returned by
`GET /rfp/tickets/{ticket_id}` as `response_handoff`:

```json
{
  "schema": "rfp_response.handoff.v1",
  "ticket_id": "...",
  "rfp_id": "...",
  "status": "under_evaluation",
  "client": {"client_name": "Vantex Retail Group", "client_hq": "spain", "currency": "EUR"},
  "metadata": {"services_requested": [], "volume": {}},
  "departments": [
    {
      "department_id": "seleccion",
      "department_name": "Talent Selection Operations",
      "owner": "Javier Almeida",
      "draft_content": "...",
      "open_questions": [],
      "evaluation_result": {"overall_pass": true},
      "evaluation_history": [],
      "iterations": 1,
      "max_iterations": 3,
      "review_status": "passed",
      "commitments": {"currency": "EUR", "time_to_close_business_days": 15},
      "reference_sources": [],
      "approval_status": null
    }
  ],
  "ticket_needs_human_review": false,
  "all_sections_passed": true,
  "summary": {"departments": 1, "passed": 1, "needs_human_review": 0},
  "currency": "EUR",
  "generated_at": "..."
}
```

Sections that exhausted the limit are present with `review_status:
"needs_human_review"`. Part 3 can add approvals and the final document; Part 2
leaves those fields null.

## Runtime environment

The pipeline runs inside the Celery worker, so dependencies live in
`backrooms/services/pyproject.toml` (no new dependencies were required):

- `langgraph` for the graph and `Send` fan-out.
- `py-readability-metrics` (NLTK Punkt data is baked into the Docker image).
- `openai` against the 4Geeks LiteLLM proxy (`RFP_LLM_MODEL` / `4GEEKS_LLM`).
- `qdrant-client` for the optional knowledge-base retrieval.

Settings (`data/pipelines/rfp_response/settings.py`, read at call time):

| Env var | Default | Purpose |
|---|---|---|
| `RFP_RESPONSE_MAX_ITERATIONS` | `3` | Total generation attempts per section |
| `RFP_RESPONSE_AUTO_START` | `1` | Start Part 2 automatically after `intake_complete` |
| `RFP_RESPONSE_STALE_AFTER_MINUTES` | `30` | Stale in-progress response threshold |
| `RFP_RESPONSE_DEADLINE_SECONDS` | `1500` | Pipeline wall-clock budget |
| `RFP_RESPONSE_MAX_CONCURRENCY` | `3` | Parallel section/evaluator limit |
| `RFP_RESPONSE_MAX_RUNNER_ATTEMPTS` | `3` | Celery redelivery restart cap |
| `RFP_RESPONSE_KB_ENABLED` | `1` | Enable Qdrant grounding |
| `RFP_RESPONSE_KB_TOP_K` | `4` | KB snippets per department |
| `RFP_RESPONSE_KB_MIN_SCORE` | `RAG_MIN_SCORE` | KB similarity floor |
| `RFP_RESPONSE_MIN_WORDS` | `80` | Readability word minimum |
| `RFP_RESPONSE_MAX_SENTENCE_WORDS` | `25` | Readability sentence proxy |
| `RFP_RESPONSE_MIN_FLESCH` | `40` | Flesch Reading Ease minimum |
| `RFP_RESPONSE_MAX_GRADE` | `14` | Flesch-Kincaid grade maximum |
| `RFP_RESPONSE_CLIENT_DENYLIST` | empty | Current-client names forbidden as references |

## Tests

```bash
# Root environment: pure generators/evaluators/compliance
uv run pytest tests/pipelines/test_rfp_response_generators.py \
  tests/pipelines/test_rfp_response_evaluators.py \
  tests/pipelines/test_rfp_response_compliance.py -q

# Backend environment: graph loop, service, storage, runner, API, Celery
cd backrooms/services
uv run pytest rfp/tests task_queue/tests/test_rfp_response_tasks.py \
  Inventory-API/tests/test_rfp_response_api.py -q
```
