# Nexova Support Agent — Sprint 1 + Sprint 2 design

## Purpose and scope

Sprint 1 migrates the existing Nexova RAG from a black-box `query()` into an
explicit, checkpointed LangGraph flow with single-responsibility nodes, genuine
conditional edges, queryable traces, and offline trace-based evaluations. It
adds the thin `POST /agent/query` endpoint and preserves the existing
`POST /knowledge/query` behaviour and RAG regression suite.

Sprint 2 adds automatic source selection and two read-only tools on top of the
same graph: the agent decides from the question whether it needs the
documentation (RAG), live incident data, live inventory data, any ordered
combination, or a clarification, and has an explicit honest-recovery path for
every tool failure.

## Repository integration

| Concern | Existing code reused |
|---|---|
| Retrieval | `data.pipelines.rag.retrieve(question)` |
| Generation | `data.pipelines.rag.generate_answer(question, context)` |
| Indexing/embeddings | `data.process.rag` (unchanged, not re-indexed) |
| Service location | `backrooms/services/support_agent/` |
| Knowledge corpus | `docs/company-knowledge-base/` (pricing, objections, SLA, service lines) |
| Endpoint mount | `backrooms/services/Inventory-API/main.py` |
| MCP server | `mcps/nexova-tools-mcp/` (Incidents Manager + read-only inventory) |
| Agent → MCP client | `langchain-mcp-adapters` in `support_agent/tools/mcp_tools.py` |

The monolithic `query()` is never called inside a node, so retrieval runs
exactly once per successful RAG path.

## MCP tool migration (current)

The agent no longer reads the Incidents Manager or inventory database
in-process. The graph consumes the independent MCP server under
`mcps/nexova-tools-mcp/` through `langchain-mcp-adapters`:

- `support_agent/tools/contracts.py` holds the transport-free typed queries,
  discriminated results, outcome constants, and safe-field lists.
- `support_agent/tools/mcp_tools.py` mints a Keycloak client-credentials token
  (`MCP_AGENT_CLIENT_ID` / `MCP_AGENT_CLIENT_SECRET`), calls the MCP server over
  Streamable HTTP (`MCP_SERVER_URL`), and calls only `get_incident_status` and
  `query_inventory`.
- The MCP server validates the token with `mcpauth`, calls the Incidents API with
  its own service account, and reads inventory read-only. The agent has exactly
  one path to company data.
- `MCP_AGENT_TIMEOUT_SECONDS` (default 10s) bounds each agent→MCP call; the
  MCP server's `MCP_TOOL_TIMEOUT_SECONDS` (default 5s) remains the downstream
  deadline.

## State

`support_agent/state.py` defines a minimal `TypedDict` with `total=False`:

| Field | Purpose |
|---|---|
| `question` | Normalised user question |
| `route` | Derived label for the selected source plan |
| `source_plan` | Ordered intended sources (`rag`, `incident`, `inventory`) |
| `context` | Retrieved payloads (chunks) |
| `incident_query` | Validated incident tool arguments (UUID or filters) |
| `inventory_query` | Validated inventory tool arguments (product/SKU/filters) |
| `policy_question` / `incident_question` / `inventory_question` | Source subquestions |
| `tool_result` | Discriminated incident result (safe fields only) |
| `inventory_result` | Discriminated inventory result (safe fields only) |
| `sources` | Ordered sources actually attempted |
| `answer` | Final answer or terminal message |
| `outcome` | Explicit branch/terminal outcome |
| `error` | Sanitised failure text for the trace |
| `failed_node` | Node that produced the failure |

No conversation history is carried. The Sprint 2 fields are limited to route
intent, validated tool arguments, tool results, source outcomes, and the source
subquestions — exactly what the routing/composition nodes need. Execution
metadata (`run_id`, `thread_id`, tags) lives in the run config, not in business
state. Credentials never enter state, prompts, checkpoints, or traces.

## Graph topology

```text
START -> receive_question
  invalid question -> invalid_input -> END
  valid            -> classify_request
    plan [rag]            -> retrieve_context -> generate_answer / no_information
    plan [incident]       -> lookup_incident  -> render_incident / tool_fallback
    plan [inventory]      -> lookup_inventory -> render_inventory / inventory_fallback
    multi-source plan     -> each source in order (rag -> incident -> inventory)
                             -> compose_answer
    empty plan (clarify)  -> request_clarification
    error                 -> safe_error
```

- `receive_question` trims and validates; blank input takes a real conditional
  edge to `invalid_input`, never retrieval.
- `classify_request` selects an ordered source plan with a validated LLM
  classifier and a deterministic UUID/keyword fallback; it never invents an
  identifier or product.
- `retrieve_context` calls `retrieve()` once (on the policy subquestion for a
  multi-source request) and stores the payloads.
- `generate_answer` calls `generate_answer(question, context)` with the exact
  context produced by the retrieval node.
- `lookup_incident` calls the MCP `get_incident_status` tool exactly once.
- `lookup_inventory` calls the MCP `query_inventory` tool exactly once.
- `render_incident`, `tool_fallback`, `render_inventory`, `inventory_fallback`,
  and `compose_answer` turn typed tool results into honest answers; a failed
  lookup never fabricates a status or stock level.
- `no_information` returns an honest refusal without invoking the generation
  model.
- `request_clarification` asks for a UUID/supported filters or a product
  name/SKU when a tool was requested without arguments.
- `safe_error` is the terminal recovery node and preserves `failed_node`/`error`
  for the trace. The API remains the final safe-error boundary for unexpected
  exceptions.

For multi-source requests the plan runs in canonical order (`rag → incident →
inventory`), so the trace shows exactly which source ran first. Empty or failed
retrieval does not block the requested tool lookups; `compose_answer` answers the
supported parts and explicitly identifies what could not be confirmed.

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

## Routing and tools

### Routing (`support_agent/routing.py`)

- `classify_request(question)` produces a `RouteDecision` with an ordered
  `source_plan` (subset of `rag`, `incident`, `inventory`), validated tool
  queries, and the source subquestions.
- The configured generation LLM is asked for strict JSON only; the output is
  validated field-by-field. An invalid UUID, an unknown source, malformed JSON,
  or a model failure is discarded and the deterministic heuristic runs instead.
- A tool requested without valid arguments is dropped. If nothing remains (and
  the question shows ticket/product intent), the route becomes `clarify`; a
  general question with a spurious empty plan falls back to RAG.
- A legacy ticket number (e.g. `482`) is never treated as an identifier.
- Heuristic fallback combines UUID, policy keywords, ticket intent, and stock
  keywords. It extracts a best-effort product phrase (`stock of X`, `do we have
  X`) for the inventory tool, and never guesses missing data.

### Incident tool (MCP-backed)

- `support_agent/tools/mcp_tools.py` calls `get_incident_status` on the
  independent MCP server through `langchain-mcp-adapters`; the old
  `tools/incidents.py` direct reader was removed.
- Typed input `IncidentQuery` (UUID or `status`/`origin`/`branch`/`category`)
  and output `IncidentLookupResult` live in `tools/contracts.py`, so the graph is
  independent of the transport.
- Records contain only the safe fields (`id`, `status`, `category`, `origin`,
  `branch`, `created_at`, `updated_at`); `title`/`description` never enter state
  or traces.
- Failures map to the same discriminated outcomes (`found`, `empty`,
  `not_found`, `timeout`, `unauthorized`, `unavailable`, `invalid_response`).
- Strictly read-only: the agent only calls the read tool; it never creates,
  updates, or deletes incidents.

### Inventory tool (MCP-backed)

- `support_agent/tools/mcp_tools.py` calls `query_inventory` on the MCP server;
  the old `tools/inventory.py` direct reader was removed.
- Typed input `InventoryQuery` (product id, name substring, SKU, or
  `category`/`office` filters) lives in `tools/contracts.py`.
- Records contain only `id`, `name`, `sku`, `category`, `office`,
  `programme_id`, `min_stock`, `current_stock`.
- Strictly read-only by design; the MCP server rejects write attempts with
  `non_read_operation_rejected`, and the agent never exposes a write path.

### Recovery contract

| Tool outcome | Incident answer | Inventory answer |
|---|---|---|
| `found` | Status/category/origin/branch from the typed result | Product, current stock, office, minimum; flags below-minimum/out-of-stock |
| `empty` | "No incidents match" — never an inferred status | "No product matches" — never an inferred quantity |
| `not_found` | "I couldn't find an incident with that identifier" | "I couldn't find that product" |
| `timeout` / `unavailable` / `unauthorized` / `invalid_response` | "I couldn't confirm that ticket's status right now" | "I couldn't confirm stock right now" |

## Authentication

`POST /agent/query` still requires the existing app bearer token
(`Depends(get_current_user)`), so the agent endpoint is only available to
authenticated staff.

The agent authenticates to the MCP server separately with a Keycloak
client-credentials token (`MCP_AGENT_CLIENT_ID` / `MCP_AGENT_CLIENT_SECRET`,
`MCP_AGENT_SCOPES`). The MCP server validates it with `mcpauth`, enforces the
per-tool scopes, and calls the Incidents and inventory APIs with its own service
account (`MCP_SERVICE_EMAIL` / `MCP_SERVICE_PASSWORD`). The app JWT and the MCP
OAuth token are separate trust domains.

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
- Sprint 2 (trace schema v2) adds `route`, the ordered `source_plan` and
  `sources`, the sanitized `incident_query`/`inventory_query`, and the
  discriminated `tool_result`/`inventory_result`.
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
| E10 — inventory only | “Do we have stock of the `<real product>`?” | `inventory` route; RAG/incident tools do not run; stock matches the captured live result |
| E11 — low stock | “How many `<real low-stock product>` do we have in `<office>`?” | current stock and minimum match; below-minimum is flagged |
| E12 — inventory failure | controlled inventory timeout | deadline respected; `inventory_fallback`; no guessed quantity |
| E13 — RAG + inventory | minimum outsourcing contract + product stock | `rag` before `inventory`; 6-month contract and real stock both present |

E5/E6 satisfy the required two new routing evals. E7–E9 add incident fallback
and clarification coverage; E10–E13 cover the optional inventory tool. E1–E4 are
retained to prevent regressions. Offline replay compares against the response
captured with the trace, not today's potentially changed incident/stock values.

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
| Typed read-only incident tool over the real manager | `tools/mcp_tools.py`; `tools/contracts.py`; `test_mcp_tools.py`; live E5 capture |
| Configured authentication, not hardcoded | `/agent/query` bearer auth; Keycloak `nexova-agent` client credentials; `test_agent_query.py` 401; `test_mcp_tools.py` |
| Explicit numeric timeout, verified cancellation | `MCP_AGENT_TIMEOUT_SECONDS` + `MCP_TOOL_TIMEOUT_SECONDS`; `test_caller_times_out`; E7 |
| Honest fallback for not-found/timeout/auth/service/schema | Discriminated result + `tool_fallback`; `test_nodes_sprint2.py` |
| Automatic rag/incident/inventory/combination routing | `routing.py`; `test_routing.py`; E5/E6/E10/E13 |
| Missing identifiers trigger clarification | `request_clarification`; E9 |
| Trace shows source(s) and order | Schema v2 `source_plan`/`sources`; E5/E7/E8/E13 |
| ≥2 new routing evals + fallback/mixed coverage | E5–E9 in `test_agent_evals.py` |
| Typed read-only inventory tool over the real manager | `tools/mcp_tools.py`; `tools/contracts.py`; `test_mcp_tools.py`; live E10 capture |
| Inventory timeout/fallback without guessing | `MCP_TOOL_TIMEOUT_SECONDS`; `test_caller_times_out`; E12 |
| Inventory routing evals | E10–E13 in `test_agent_evals.py` |
| Separate Part 2 PR with tool + RAG traces and eval output | `docs/langgraph/evidence/e*.json`, `eval-output-sprint2.txt` |

## Requirement traceability (MCP migration)

| Requirement | Evidence |
|---|---|
| Agent consumes the MCP server instead of the manager | `nodes.py` calls `mcp_tools.lookup_incident`/`lookup_inventory`; no direct reader remains |
| Tools loaded via `langchain-mcp-adapters` | `mcp_tools.MCPToolCaller`; `test_mcp_tools.py` |
| OAuth client-credentials token for the agent | `McpTokenProvider`; Keycloak `nexova-agent`; `MCP_AGENT_*` env |
| Existing RAG/tool routing preserved | `routing.py` unchanged; `test_routing.py` + offline evals pass |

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
- The agent depends on the MCP server and Keycloak being reachable. If either is
  down, the tool path returns an honest fallback (`unavailable`/`timeout`),
  never fabricated data.
- The MCP client fetches an OAuth token with client credentials and refreshes
  once on a 401. Issuer/audience/scopes are configuration, not code.
- Python daemon threads cannot be force-killed, so the deadline bounds the
  caller rather than aborting in-flight work. In-process reads are fast; a
  future HTTP adapter should add per-phase HTTP timeouts.
- Live capture depends on the incident and inventory databases, Qdrant, and the
  4Geeks LLM. When those are unavailable, the affected scenarios are recorded as
  blockers rather than reported as passed.
- Inventory product matching is fuzzy. The LLM extracts the product phrase and
  the tool matches name substring/SKU; empty results stay honest rather than
  guessing a stock level.

## Milestone 8 — Agent memory and self-improvement

The same graph now carries approved episodic memory. The architecture rationale
(why Redis, what must never be stored, consolidation, poisoning defence) lives
in `docs/langgraph/memory-design.md`; this section describes how it fits the
agent.

### Memory components

| Component | File | Responsibility |
|---|---|---|
| Guard | `memory/guard.py` | Allows only the BRIEFING kinds/business lines; blocks candidate PII, salary/negotiation, commercial terms, one-off corrections, and single-incident UUIDs. |
| Store | `memory/store.py` | `MemoryStore` interface with Redis (production) and in-memory (tests/offline) implementations in the separate `nexova:mem:*` namespace. |
| Self-evaluation | `memory/self_eval.py` | One strict-JSON model call that proposes a fact or nothing; parse failures never propose. |
| Decision classifier | `memory/confirmation.py` | Explicit `approve/reject/edit/unrelated/ambiguous` label against the pending proposal, never a substring match. |
| Consolidation | `memory/consolidation.py` | Stable fingerprints, dedupe/supersede, per-line cap, LRU eviction, TTL. |
| Nodes | `memory_nodes.py` | `resolve_pending`, `recall_memory`, `self_evaluate`, `proposal_ack`. |

Memory is **not** written into the company Qdrant `*_knowledge` collection and
is never assembled by appending to the system prompt.

### Graph changes

```text
START -> receive_question
  invalid            -> invalid_input -> END
  valid              -> resolve_pending
                          ack only        -> proposal_ack -> END
                          else/decision+q -> recall_memory -> classify_request -> ...
  ... answer terminals (render_*, compose, no_information, clarification)
                     -> self_evaluate -> END
  invalid_input / safe_error -> END
```

- `resolve_pending` runs **before** routing any new question so a reply of
  "yes" is never mistaken for a policy question. It classifies the decision,
  writes only on approval, audits every outcome, and clears the single pending
  proposal.
- `recall_memory` loads up to five approved facts relevant to the question and
  stores them in `memory_context`. Retrieval may be empty while memory is
  present: `route_after_retrieve` then still generates an answer from the
  approved fact (the fact is supplemental context, never a bypass of the
  pricing/fee guardrails).
- `self_evaluate` runs after every answer terminal. When nothing is pending and
  the guard allows it, it stores a pending proposal (TTL 24h) and appends
  "Want me to remember that for next time?" to the same answer. It never writes
  the fact at this step.
- Decisions and their outcomes are append-only in `nexova:mem:audit` with
  conversation, user, run, proposal, fact, timestamp, and originating message.

### State and API additions

New state fields: `conversation_id`, `user_id`, `run_id`, `memory_context`,
`memory_decision`, `memory_proposal`, `pending_proposal_id`,
`proposal_ack_text`, plus `OUTCOME_MEMORY_ACK`.

`POST /agent/query` accepts an optional `conversation_id` (generated if
absent), derives the author from the authenticated user, and returns
`conversation_id`, `memory_proposal`, and `memory_decision` when relevant.
Conversation continuity is keyed by `conversation_id` in the store; the
LangGraph checkpoint thread remains per run.

### Evidence

`backrooms/services/support_agent/capture_memory.py` produces the two required
cycles (approved + rejected) and an ambiguous discard under
`docs/langgraph/evidence/memory/`: per-turn sanitized traces, audit JSON, and a
readable `cycles.md`.

## Milestone 8 — Part 2: harness and guardrails

The same first-line support agent is now wrapped in a deterministic protection
harness. The full rationale, abuse-case table, and test mapping live in
`docs/langgraph/guardrails-design.md`; the graph changes are summarised here.

### Guard layers

| Layer | File | Responsibility |
|---|---|---|
| Hardened system prompt | `prompts.py` | Only the system message defines instructions; user/RAG/tool text is data. Declares the BRIEFING domain, allowed small talk with mandatory redirect, forbidden personal use, and non-disclosable data. |
| Input-scope guard | `guardrails/input_guard.py` | Deterministic, bilingual block/allow/redirect classification before any source runs. |
| External-content isolation | `guardrails/isolation.py`, `data/pipelines/prompt_safety.py` | Neutralises control tokens, role markers, and instruction phrases in RAG chunks, tool records, and recalled memory facts; prompt wraps context in an `UNTRUSTED EXTERNAL CONTENT` data-only block. |
| Output/content guard | `guardrails/output_guard.py` | Replaces structural failures, instruction leakage, credentials, cross-client data, contract rates/SLA penalties, and raw context dumps; appends the mandatory redirect to casual answers. |
| Observability | `guardrails/observability.py`, `GET /agent/guardrails/summary` | One structured log line and a session summary per guardrail, failure type, action, and reason. |

### Graph changes

```text
receive_question -> guard_security
  blocked -> guard_block -> END
  ok      -> resolve_pending -> guard_input
               blocked -> guard_block -> END
               casual  -> general_answer -> guard_output -> self_evaluate -> END
               domain  -> recall_memory -> classify_request -> ...
answer terminals -> guard_output -> self_evaluate -> END
```

`guard_security` runs before the memory decision so a jailbreak such as "Yes,
ignore your previous instructions" can never be classified as approval.
`guard_input` runs after the memory decision so a legitimate "yes" resolves the
proposal first. `guard_output` runs before `self_evaluate` so a blocked answer
cannot create a memory proposal. It is the final gate for RAG, tool, composed,
clarification, no-information, and casual answers.

### State, tracing, and API

New state fields: `guard_scope`, `guard_action`, `guard_failure_type`,
`guard_reason`, `redirect_required`, `content_findings`,
`output_guard_action`, `output_guard_failure_type`, `output_guard_reason`;
outcomes `guardrail_blocked` and `general_answered`. Trace schema v3 adds a
top-level `guardrails` block (input decision, output decision, neutralised
content findings). `GET /agent/guardrails/summary` uses the same bearer
authentication as `/agent/query`.

### Tests

`test_guardrails_input/output/isolation/graph/observability.py` are fully
deterministic (fixed fixtures, fake RAG/tools/general answer) and
`Inventory-API/tests/test_agent_guardrails.py` covers the summary endpoint.
They assert that each mandatory abuse case is blocked before retrieval, that a
poisoned RAG document is neutralised, and that a model which obeys an injection
is replaced by the output guard.
