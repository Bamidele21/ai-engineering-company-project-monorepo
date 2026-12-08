# RFP intake pipeline (`rfp_intake`)

Dedicated LangGraph workflow for Milestone 9, Part 1. It is **not** part of the
support-agent / CX graph and it never touches the database: the backend runner
(`backrooms/services/rfp/runner.py`) owns persistence and status transitions.

## Graph

```
START -> classify
           |-- is_rfp=false --> discard -> END
           |-- is_rfp=true  --> extract_metadata -> orchestrate
                                                      |
                                    Send fan-out (1 per active department)
                                                      |
                                             department_worker x N
                                                      |
                                                   synthesize -> END
```

- `classify` accepts formal and informal Nexova RFPs; vendor pitches, CVs,
  invoices, and other documents are rejected.
- `orchestrate` activates only the departments whose services appear in the
  document. It never defaults to all three; unknown departments are recorded in
  `unrecognized_departments` and the synthesizer escalates them.
- Each `department_worker` receives **only** the shared metadata and that
  department's verbatim extracts (a `Send` payload is the node's whole input),
  so it cannot invent volumes from unrelated sections.
- `synthesize` produces the Sales-facing summary and `what_to_ask` list with the
  department owner names.

## Statuses (Part 1)

| Status | Meaning |
|---|---|
| `analyzing` | Upload accepted; PDF conversion, classification, and department analysis are running |
| `discarded` | Classifier rejected the document as a non-RFP; the reason is stored in `classification.reason` |
| `intake_complete` | Synthesizer finished; metadata, per-department key aspects, and the Part 2 handoff are persisted |
| `failed` | Operational escalation (conversion error, malformed LLM output after one repair retry, timeout). Never a business outcome; requeue with `scripts/reprocess_rfp.py` |

Part 1 never writes `waiting_for_approval` or later-part statuses.

## Part 2 handoff contract (`rfp_intake.handoff.v1`)

Stored in `rfp_tickets.handoff_payload` and returned by
`GET /rfp/tickets/{ticket_id}`:

```json
{
  "schema": "rfp_intake.handoff.v1",
  "ticket_id": "...",
  "rfp_id": "NXV-RFP-1A2B3C4D",
  "status": "intake_complete",
  "metadata": {
    "client_name": "Vantex Retail Group",
    "client_hq": "spain",
    "currency": "EUR",
    "services_requested": ["executive search", "corporate training"],
    "departments_needed": ["seleccion", "capacitacion"],
    "scope": "...",
    "deadline": "...",
    "budget_range": null,
    "volume": {"roles": 5, "training_participants": 40},
    "missing_fields": ["budget_range"],
    "readability": {"word_count": 211, "metrics_available": true}
  },
  "departments": [
    {
      "department_id": "seleccion",
      "owner": "Javier Almeida",
      "key_aspects": {
        "summary": "...",
        "what_nexova_needs": ["Role profiles"],
        "volume_figures": {"roles": 5},
        "estimated_effort": "...",
        "source_quotes": ["..."]
      },
      "open_questions": ["..."]
    }
  ],
  "synthesis": {
    "summary": "...",
    "what_to_ask": [
      {"department_id": "seleccion", "owner": "Javier Almeida", "ask": "Role profiles"}
    ],
    "coordination_notes": [],
    "unknown_departments": []
  },
  "markdown_path": "data/raw/rfp/<ticket_id>/document.md",
  "completed_at": "2026-12-07T10:00:00+00:00"
}
```

Part 2 starts from `ticket_id` plus this payload and can reuse `markdown_path`
without re-parsing the PDF.

## Runtime environment

The pipeline runs inside the Celery worker, so its Python dependencies live in
`backrooms/services/pyproject.toml` (not `data/pipelines/pyproject.toml`):

- `markitdown[pdf]` for PDF -> Markdown
- `py-readability-metrics` (+ NLTK Punkt data; the Dockerfile downloads it)
- `openai` against the 4Geeks LiteLLM proxy (`4GEEKS_*`)

Important settings: `RFP_RAW_DIR`, `RFP_MAX_UPLOAD_BYTES`,
`RFP_MAX_MARKDOWN_CHARS`, `RFP_STALE_AFTER_MINUTES`, optional `RFP_LLM_MODEL`.

## Tests

```bash
# Pure agents (root environment)
uv run pytest tests/pipelines/test_rfp_classifier.py \
  tests/pipelines/test_rfp_worker.py \
  tests/pipelines/test_rfp_orchestrator.py \
  tests/pipelines/test_rfp_extract.py -q

# Backend runner/graph (from backrooms/services)
cd backrooms/services
uv run pytest rfp/tests -q
```

## Part 2 consumer

Part 2 (`data/pipelines/rfp_response/`) starts from `ticket_id` plus the
`rfp_intake.handoff.v1` payload and never re-parses the PDF. Its graph,
evaluation contract, statuses, and `rfp_response.handoff.v1` Part 3 handoff are
documented in [../rfp_response/README.md](../rfp_response/README.md).
