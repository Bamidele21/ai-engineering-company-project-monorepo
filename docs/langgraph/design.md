# Nexova Support Agent — Sprint 1 + Sprint 2 design

## Purpose and scope

Sprint 1 migrates the existing Nexova RAG from a black-box `query()` into an
explicit, checkpointed LangGraph flow with single-responsibility nodes, genuine
conditional edges, queryable traces, and offline trace-based evaluations. It
adds the thin `POST /agent/query` endpoint and preserves the existing
`POST /knowledge/query` behaviour and RAG regression suite.

Sprint 2 adds automatic source selection and a read-only incident tool on top of
the same graph: the agent decides from the question whether it needs the
documentation (RAG), live incident data, both, or a clarification, and has an
explicit honest-recovery path for every tool failure. The optional inventory
tool is deferred until all incident/routing gates pass.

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
| `route` | Selected source plan: `rag` / `incident` / `both` / `clarify` |
| `context` | Retrieved payloads (chunks) |
| `incident_query` | Validated tool arguments (UUID or supported filters) |
| `policy_question` / `incident_question` | Mixed-request subquestions |
| `tool_result` | Discriminated incident result (safe fields only) |
| `sources` | Ordered sources actually attempted (`rag`, `incident`) |
| `answer` | Final answer or terminal message |
| `outcome` | Explicit branch/terminal outcome |
| `error` | Sanitised failure text for the trace |
| `failed_node` | Node that produced the failure |

No conversation history is carried. The Sprint 2 fields are limited to route
intent, validated tool arguments, the tool result, source outcomes, and the two
mixed-request subquestions — exactly what the routing/composition nodes need.
Execution metadata (`run_id`, `thread_id`, tags) lives in the run config, not in
business state. Credentials never enter state, prompts, checkpoints, or traces.

## Graph topology

```text
START -> receive_question
  invalid question -> invalid_input -> END
  valid            -> classify_request
    rag      -> retrieve_context -> generate_answer / no_information / safe_error
    incident -> lookup_incident  -> render_incident / tool_fallback
    both     -> retrieve_context -> generate_answer -> lookup_incident -> compose_answer
    clarify  -> request_clarification
    error    -> safe_error
```

- `receive_question` trims and validates; blank input takes a real conditional
  edge to `invalid_input`, never retrieval.
- `classify_request` selects the route with a validated LLM classifier and a
  deterministic UUID/keyword fallback; it never invents an identifier.
- `retrieve_context` calls `retrieve()` once (on the policy subquestion for a
  mixed request) and stores the payloads.
- `generate_answer` calls `generate_answer(question, context)` with the exact
  context produced by the retrieval node.
- `lookup_incident` calls the read-only incident tool exactly once.
- `render_incident`, `tool_fallback`, and `compose_answer` turn the typed tool
  result into an honest answer; a failed lookup never fabricates a status.
- `no_information` returns an honest refusal without invoking the generation
  model.
- `request_clarification` asks for a UUID/supported filters for a legacy ticket.
- `safe_error` is the terminal recovery node and preserves `failed_node`/`error`
  for the trace. The API remains the final safe-error boundary for unexpected
  exceptions.

For a mixed (`both`) request, retrieval and generation run before the incident
lookup so the trace shows `rag` before `incident`. Empty or failed retrieval does
not block the requested lookup: `compose_answer` answers the supported part and
explicitly identifies what could not be confirmed.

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

## Routing and incident tool

### Routing (`support_agent/routing.py`)

- `classify_request(question)` produces a `RouteDecision` with the route, a
  validated `IncidentQuery`, and the two mixed-request subquestions.
- The configured generation LLM is asked for strict JSON only; the output is
  validated field-by-field. An invalid UUID, an unknown route, malformed JSON,
  or a model failure is discarded and the deterministic heuristic runs instead.
- A lookup route with no UUID/filters is downgraded to `clarify`. A legacy
  ticket number (e.g. `482`) is never treated as an identifier.
- Heuristic fallback: UUID present → `incident` (or `both` when policy keywords
  are also present); policy keywords → `rag`; ticket intent without a UUID →
  `clarify`; otherwise `rag`.

### Incident tool (`support_agent/tools/incidents.py`)

- Typed input `IncidentQuery` (UUID or `status`/`origin`/`branch`/`category`)
  validated against `packages.shared.incidents`.
- Typed output `IncidentLookupResult` with a discriminated `outcome`:
  `found`, `empty`, `not_found`, `timeout`, `unauthorized`, `unavailable`,
  `invalid_response`. Records exist only on success and contain only safe fields
  (`id`, `status`, `category`, `origin`, `branch`, `created_at`, `updated_at`).
- Reads the **real** existing incident manager through its service layer
  (`get_incident` / `list_incidents`) with the application's SQL session — the
  in-process transport the Part 2 context accepts. No simulated/parallel data.
- Strictly read-only: it never creates, updates, or deletes incidents.
- Explicit `DEFAULT_TOOL_DEADLINE = 5.0` seconds (override
  `AGENT_INCIDENT_TIMEOUT_SECONDS`), enforced with a daemon worker thread so the
  caller stops waiting at the deadline. Tests prove bounded completion with a
  deliberately slow reader.
- The reader is injectable, so unit tests never touch the live database.

### Recovery contract

| Tool outcome | Answer |
|---|---|
| `found` | Rendered status/category/origin/branch from the typed result |
| `empty` | "No incidents match" — never an inferred status |
| `not_found` | "I couldn't find an incident with that identifier" |
| `timeout` / `unavailable` / `unauthorized` / `invalid_response` | "I couldn't confirm that ticket's status right now" |

## Authentication

`POST /agent/query` requires the existing bearer token
(`Depends(get_current_user)`, the same TinyDB JWT used by the incident manager),
so live incident lookups are only available to authenticated staff. The tool
itself reads in-process; the endpoint is the authorization boundary. The incident
manager's own GET endpoints remain authenticated as before.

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
- Sprint 2 (trace schema v2) adds `route`, ordered `sources`, the sanitized
  `incident_query`, and the discriminated `tool_result`.
- Retrieval contributes `context_count` and `source_documents` only — raw chunk
  text is never exported.
- Incident records are projected to safe fields only; `title` and `description`
  (derived from customer text) are never exported, and no credentials enter the
  trace.
- The trace can be written to JSON (`TraceResult.save` / `write_trace_json`)
  and read back (`read_trace_json`).

The committed JSON exports under `tests/pipelines/fixtures/agent_traces/` are
what the offline evals replay; they need no network, model, or vector store.
Full traces remain queryable in LangSmith.

## API contract

`POST /agent/query` (requires `Authorization: Bearer <token>`)

```json
{ "question": "..." }
```

```json
{ "answer": "...", "run_id": "..." }
```

- Missing/invalid bearer token → `401`.
- Blank/missing/oversized input → `422` at the Pydantic boundary.
- `no_information`, clarification, tool fallback, and composed answers → `200`
  with the honest answer.
- `safe_error` / unexpected failure → `503` with a generic message; internals
  and stack traces are never returned.
- The router contains no retrieval/routing/tool logic: it authenticates, invokes
  the compiled graph through `run_graph`, and maps outcomes.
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
| E5 — tool only | “What is the current status of incident `<real UUID>`?” | `incident` route; `lookup_incident` runs, RAG nodes do not; answer status/category match the captured live API result |
| E6 — RAG only | “What is Nexova's standard headhunting fee?” | `rag` route; no tool node; answer states 22% of gross annual salary |
| E7 — tool failure | controlled timeout against the real service | 5.0s deadline respected; `tool_fallback`; no guessed status |
| E8 — both sources | status of `<real UUID>` + minimum outsourcing contract | `rag` before `incident`; status matches tool output; policy answer states 6 months |
| E9 — clarification | “What is the status of ticket 482?” | `clarify`; no fabricated UUID/status and no tool call |

E5/E6 satisfy the required two new routing evals; E7–E9 add fallback and
clarification coverage. E1–E4 are retained to prevent regressions. Offline
replay compares against the response captured with the trace, not today's
potentially changed incident status.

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

## Requirement traceability (Part 2)

| Requirement | Evidence |
|---|---|
| Typed read-only incident tool over the real manager | `tools/incidents.py`; `test_tools_incidents.py`; live E5 capture |
| Configured authentication, not hardcoded | `/agent/query` bearer auth; in-process reader; `test_agent_query.py` 401 |
| Explicit numeric timeout, verified cancellation | `DEFAULT_TOOL_DEADLINE = 5.0`; slow-reader test; E7 |
| Honest fallback for not-found/timeout/auth/service/schema | Discriminated result + `tool_fallback`; `test_nodes_sprint2.py` |
| Automatic rag/incident/both/clarify routing | `routing.py`; `test_routing.py`; E5/E6 |
| Missing identifiers trigger clarification | `request_clarification`; E9 |
| Trace shows source(s) and order | Schema v2 `sources`; E5/E7/E8 |
| ≥2 new routing evals + fallback/mixed coverage | E5–E9 in `test_agent_evals.py` |
| Separate Part 2 PR with tool + RAG traces and eval output | `docs/langgraph/evidence/e*.json`, `eval-output-sprint2.txt` |
| Inventory stretch deferred | Not implemented; documented decision |

## Risks and notes

- LangSmith credentials must be present for live traces; the sanitized export
  remains available for offline evaluation regardless.
- The SQLite checkpointer is suitable for a single local milestone instance;
  multi-replica durable storage is a separate deployment decision.
- E3 depends on the live corpus returning no above-threshold context for the
  chosen question; the fixture records the actual retrieval outcome.
- Regenerate `backrooms/services/requirements.txt` whenever `pyproject.toml`
  dependencies change (the backend Docker image installs from it).

### Sprint 2 risks

- LLM routing is probabilistic. The strict validation plus deterministic
  heuristic fallback guarantees a route; the fixtures record the actual live
  run, and routing unit tests use injected fake clients.
- The in-process incident reader goes through the service layer rather than the
  HTTP endpoint. The bearer-protected `/agent/query` endpoint preserves the
  authorization boundary; the adapter is isolated so a future HTTP transport can
  replace it without changing the nodes.
- Python daemon threads cannot be force-killed, so the deadline bounds the
  caller rather than aborting in-flight work. In-process reads are fast; a
  future HTTP adapter should add per-phase HTTP timeouts.
- Live capture depends on the incident database, Qdrant, and the 4Geeks LLM. When
  those are unavailable, the affected scenarios are recorded as blockers rather
  than reported as passed.
- Inventory lookup is intentionally deferred; adding it later must reuse the
  same typing, deadline, fallback, and evidence rules.
