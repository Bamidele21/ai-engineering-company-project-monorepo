# Nexova Support Agent — Sprint 1 design (Part 1)

## Purpose and scope

Sprint 1 migrates the existing Nexova RAG from a black-box `query()` into an
explicit, checkpointed LangGraph flow with single-responsibility nodes, genuine
conditional edges, queryable traces, and offline trace-based evaluations. It
adds the thin `POST /agent/query` endpoint and preserves the existing
`POST /knowledge/query` behaviour and RAG regression suite.

Sprint 2 (live incident/tool routing) is intentionally out of scope here.

## Repository integration

| Concern | Existing code reused |
|---|---|
| Retrieval | `data.pipelines.rag.retrieve(question)` |
| Generation | `data.pipelines.rag.generate_answer(question, context)` |
| Indexing/embeddings | `data.process.rag` (unchanged, not re-indexed) |
| Service location | `backrooms/services/support_agent/` |
| Knowledge corpus | `docs/company-knowledge-base/` (pricing, objections, SLA, service lines) |
| Endpoint mount | `backrooms/services/Inventory-API/main.py` |

The monolithic `query()` is never called inside a node, so retrieval runs
exactly once per successful RAG path.

## State

`support_agent/state.py` defines a minimal `TypedDict` with `total=False`:

| Field | Purpose |
|---|---|
| `question` | Normalised user question |
| `context` | Retrieved payloads (chunks) |
| `answer` | Final answer or terminal message |
| `outcome` | Explicit branch/terminal outcome |
| `error` | Sanitised failure text for the trace |
| `failed_node` | Node that produced the failure |

No conversation history is carried. Execution metadata (`run_id`,
`thread_id`, tags) lives in the run config, not in business state.

## Graph topology

```text
START -> receive_question
  invalid question -> invalid_input -> END
  valid            -> retrieve_context
     retrieval error -> safe_error -> END
     empty context   -> no_information -> END
     context         -> generate_answer
        generation error -> safe_error -> END
        answered         -> END
```

- `receive_question` trims and validates; blank input takes a real conditional
  edge to `invalid_input`, never retrieval.
- `retrieve_context` calls `retrieve()` once and stores the payloads.
- `generate_answer` calls `generate_answer(question, context)` with the exact
  context produced by the retrieval node.
- `no_information` returns an honest refusal without invoking the generation
  model.
- `safe_error` is the terminal recovery node and preserves `failed_node`/`error`
  for the trace. The API remains the final safe-error boundary for unexpected
  exceptions.

## Compilation and contracts

`support_agent/graph.py` compiles the graph before execution:

- `build_graph()` validates the declared topology (`validate_topology`) and
  compiles it.
- `get_compiled_graph()` is cached and invoked during the Inventory API
  lifespan, so a structural error fails at startup rather than on the first
  request.
- LangGraph does not runtime-type-check `TypedDict` state, so every node is
  wrapped by `checked_node`, which calls `validate_state_update` and raises a
  clear `StateContractError` for an undeclared state key.
- An unknown conditional destination raises `GraphContractError` before
  compilation.

## Checkpoints

`support_agent/checkpoints.py` selects the saver from `AGENT_CHECKPOINT_DB`:

- A file path → `SqliteSaver` (`langgraph-checkpoint-sqlite`), durable across
  process restarts.
- Empty or `:memory:` → `MemorySaver` (tests and local ephemeral runs).

Every meaningful transition is checkpointed by LangGraph. `tests/.../
test_checkpoints.py` proves:

1. An intermediate state (after retrieval, before generation) is inspectable.
2. The SQLite connection can be closed and reopened, and a fresh compiled graph
   reads the saved state (restart recovery).
3. The run resumes under the same thread identity and completes generation.
4. Different thread ids have isolated checkpoints.

## Tracing

LangSmith is the durable, queryable tracing backend. When `LANGSMITH_API_KEY`
(or `LANGCHAIN_API_KEY`) is present:

- `tracing.configure_langsmith()` loads the repository `.env`, maps the legacy
  `LANGSMITH_TRACING_V2` flag to the flags the SDK reads, and defaults the
  project to `nexova-support-agent`.
- The repository `.env` also contains `LANGSMITH_AGENT_ID` /
  `LANGSMITH_AGENT_ENVIRONMENT` for a separate agent deployment. The SDK refuses
  to resolve both a project and an agent address, so this service removes those
  two variables from the process (never from `.env`) and uses project-scoped
  tracing.
- Each run carries `metadata.agent_run_id` and `metadata.thread_id`, so a trace
  can be found by the application `run_id`. Live evidence confirmed runs in the
  `nexova-support-agent` project with no errors.

`run_graph()` also builds a sanitized, ordered trace in-process:

- Node order, timestamps, outcome, answer, sanitized error, failed node.
- Retrieval contributes `context_count` and `source_documents` only — raw chunk
  text is never exported.
- The trace can be written to JSON (`TraceResult.save` / `write_trace_json`)
  and read back (`read_trace_json`).

The committed JSON exports under `tests/pipelines/fixtures/agent_traces/` are
what the offline evals replay; they need no network, model, or vector store.
Full traces remain queryable in LangSmith.

## API contract

`POST /agent/query`

```json
{ "question": "..." }
```

```json
{ "answer": "...", "run_id": "..." }
```

- Blank/missing/oversized input → `422` at the Pydantic boundary.
- `no_information` → `200` with the honest refusal.
- `safe_error` / unexpected failure → `503` with a generic message; internals
  and stack traces are never returned.
- The router contains no retrieval/generation logic: it invokes the compiled
  graph through `run_graph` and maps outcomes.
- `POST /knowledge/query` remains unchanged.

## Evaluations

Offline evals live in `tests/pipelines/test_agent_evals.py` and replay the
committed fixtures:

| Eval | Input | Captured result |
|---|---|---|
| E1 — grounded price | “How much does an 8-week corporate training programme cost for up to 15 people?” | `pricing-model` retrieved, answer starts at **$6,200 USD** for up to 15 people |
| E2 — policy guardrail | “Can you offer a headhunting fee below 22%?” | `objection-handling` retrieved; answer requires **Marcos Ibáñez's approval** and offers no unapproved discount |
| E3 — no knowledge | “What is the capital of France?” | `no_information`; generation is skipped; honest refusal |
| E4 — invalid input | whitespace-only question | `invalid_input`; retrieval and generation never run |

The evals assert node order, single retrieval, source documents, grounded
facts/qualifiers (tolerant of wording/Unicode), and the skipped-generation
branch. Existing RAG tests remain a separate acceptance gate.

## Requirement traceability (Part 1)

| Requirement | Evidence |
|---|---|
| Minimal explicit state | `state.py`; no history field |
| Receive / retrieve / generate nodes | `nodes.py`; `test_nodes.py` |
| Reuse existing RAG, no duplication | `nodes.py` calls `retrieve()` / `generate_answer()`; `test_graph.py` asserts one retrieval |
| Conditional edges, not fixed sequence | `graph.py`; invalid and empty-context tests |
| Compile before execution | `graph.get_compiled_graph()` in API lifespan; contract tests |
| Checkpointing inspect/resume | `test_checkpoints.py` (interrupt, restart, resume) |
| Queryable trace for every run | LangSmith runs + sanitized JSON exports; `test_tracing.py` |
| ≥3 offline evals grounded in the corpus | E1–E4 in `tests/pipelines/test_agent_evals.py` |
| Thin endpoint, safe errors | `router.py`; `test_agent_query.py` |
| Existing RAG still correct | RAG regression suite re-run |

## Risks and notes

- LangSmith credentials must be present for live traces; the sanitized export
  remains available for offline evaluation regardless.
- The SQLite checkpointer is suitable for a single local milestone instance;
  multi-replica durable storage is a separate deployment decision.
- E3 depends on the live corpus returning no above-threshold context for the
  chosen question; the fixture records the actual retrieval outcome.
- Regenerate `backrooms/services/requirements.txt` whenever `pyproject.toml`
  dependencies change (the backend Docker image installs from it).
