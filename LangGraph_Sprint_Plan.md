# Nexova LangGraph — Two-Sprint Implementation Plan

## 1. Objective and planning assumptions

Deliver a traceable support agent for Nexova's customer support team: first migrate the existing RAG into an explicit, checkpointed LangGraph flow; then add read-only access to current incident data with automatic source selection and honest recovery paths.

**Requirements:** [Part 1: migration and agent flow](Langraph1context.md) and [Part 2: external tools](langraph2context.md). The second filename in the request corresponds to the repository's `langraph2context.md`.

- **Duration assumption:** two consecutive two-week sprints, ten working days each. Dates and named owners are assigned at kickoff; estimates assume backend/AI implementation with QA/reviewer support.
- **Sprint 1:** Part 1, branch `feature/langgraph-agent-base`, independently reviewed PR labelled `langgraph-agent-base`.
- **Sprint 2:** Part 2, branch `feature/langgraph-external-tools`, independently reviewed PR labelled `langgraph-external-tools`.
- **Dependency gate:** Sprint 2 requires Sprint 1's compiled graph, persisted traces, checkpoint demonstration, passing evals, and RAG regression checks. Prefer branching from updated `main` after Part 1 merges; a stacked branch is acceptable if reviewed separately.
- **Scope priority:** incident lookup is mandatory; inventory lookup is a stretch goal after all required gates pass. A new frontend is not required by either context.
- This document plans future implementation. Commands, deliverables, and acceptance checks below are not claims of completed work.

## 2. Repository baseline and integration decisions

| Area | Existing evidence | Planned integration |
|---|---|---|
| RAG preparation | `data/process/rag.py` owns `setup()` and `embed()` | Reuse existing indexing/embeddings; no duplicate implementations or unnecessary reindexing. |
| RAG execution | `data/pipelines/rag.py` exposes `retrieve()`, `generate_answer()`, and `query()` | Separate graph nodes call `retrieve(question)` and `generate_answer(question, context)` exactly once per successful RAG path. Keep `query()` for the existing endpoint. |
| Knowledge API | `backrooms/services/knowledge/router.py`, `POST /knowledge/query` | Add a coexisting `POST /agent/query`; mount its router in `backrooms/services/Inventory-API/main.py`. |
| Service layout | Existing modules live in `backrooms/services/` | Implement the contexts' logical `services/<agent-service>/` as `backrooms/services/support_agent/`. |
| Knowledge corpus | Four Markdown documents in `docs/company-knowledge-base/` | Preserve Nexova commercial policies, thresholds, and grounded answers. No file named `company-BRIEFING.md` was found; use these actual corpus files for factual acceptance fixtures. |
| Incident manager | `backrooms/services/incidents/router.py` and `schemas.py` | Read authenticated `GET /api/incidents` and `GET /api/incidents/{incident_id}` over HTTP, using the existing backend HTTP client dependency. |
| Incident identifiers | Detail route accepts a UUID; list filters are `status`, `origin`, `branch`, and `category` | Do not assume the example ticket `482` is a valid identifier. Ask for a UUID or supported filters; do not invent an identifier mapping. |
| Incident response | `IncidentRead`: `id`, `title`, `description`, `category`, `status`, `origin`, `branch`, `created_at`, `updated_at` | Type the tool contract against these fields; use `origin`, not an invented `source` API field. |
| Inventory | Existing `/inventory/products` routes in `Inventory-API/routers/inventory.py` | Inspect actual product fields/auth before implementing the optional separate inventory tool. |

The memory bank's project brief is stale, and `techContext.md` incorrectly describes the populated root context as a placeholder. This plan follows the two LangGraph contexts, the current Nexova root briefing, and the source files above.

### Proposed shared architecture

- **Minimal state:** question, retrieved context, answer, and a typed outcome/error code. Sprint 2 adds route intent, validated tool arguments, tool result, and source outcomes only where needed. No full conversation history.
- **Execution metadata:** separate `run_id`, checkpoint `thread_id`, and tracing configuration from business state. Credentials stay in request/runtime configuration, never state, prompts, checkpoints, or traces.
- **Compilation:** build and compile once during application startup. Add explicit topology/schema contract checks where LangGraph does not enforce them; compilation alone does not guarantee runtime type validation or detect every disconnected node.
- **Checkpointing:** proposed local milestone implementation uses a durable SQLite checkpointer, configured outside tracked source. Add its compatible adapter with `uv add langgraph-checkpoint-sqlite` if required by the selected LangGraph version. Verify state recovery after rebuilding the graph process, not merely within one invocation.
- **Tracing:** persist structured, queryable run records, either through an available tracing backend or a local JSONL store with a run-ID lookup/export utility. Record node order, route decisions, sanitized outputs, source references, timestamps, terminal outcome, and errors. Console logs alone do not meet the requirement.
- **Trace-based evaluation:** capture versioned run exports, then evaluate those saved traces offline. Keep live trace capture separate from evaluation; test doubles are appropriate for isolated tests, but live-tool delivery evidence must come from the real incident manager.
- **API contract:** proposed authenticated request `{ "question": "..." }`, response `{ "answer": "...", "run_id": "..." }`. Internal chunks, similarity scores, tokens, and stack traces are not returned. Transport validation/auth belongs at the endpoint boundary; routing and answer logic belong in the graph.

## 3. Sprint 1 — Explicit RAG graph, checkpointing, and evidence

**Sprint goal:** a user can ask the compiled graph a Nexova knowledge question and obtain the existing grounded behaviour, with an inspectable trace and recoverable state.

### Backlog and sequence

| ID | Window / owner | Work and dependency | Acceptance criteria |
|---|---|---|---|
| S1-01 | Days 1–2 / backend + AI | Establish baseline; run existing RAG tests; create `feature/langgraph-agent-base`; run `uv add langgraph` in `backrooms/services`; confirm compatible checkpoint adapter and existing dependency-export workflow. | Existing RAG behaviour/results recorded; dependency changes limited to the active service environment; graph/state/API contracts documented. Never use `pip install` or `pipenv`. |
| S1-02 | Days 2–4 / AI | Implement `state.py`, `nodes.py`, and `graph.py` after S1-01. Add receive/validate, retrieve, generate, invalid-input, no-context, and safe-error handling. | Nodes have single responsibilities; generation receives the exact retrieved context; retrieval is not repeated through monolithic `query()`. Blank input and empty retrieval take real conditional branches. |
| S1-03 | Days 4–5 / backend | Compile at startup; validate topology and state contracts; add persistent checkpointer after S1-02. | Broken graph setup fails clearly before serving; meaningful transitions are checkpointed; a saved intermediate state is inspectable and resumable under the same thread identity. |
| S1-04 | Days 5–6 / backend | Add trace storage, event schema, lookup/export utility, and node-error instrumentation after S1-02. | Every invoked run, including invalid input and failed nodes, has a durable queryable trace; ordered node outputs and terminal outcome can be inspected after completion. |
| S1-05 | Days 6–7 / backend | Add `router.py` and request/response models; mount `POST /agent/query` after S1-03/S1-04. | Endpoint invokes the compiled graph without retrieval/generation logic; invalid input is clear, upstream failures are safe, and existing `/knowledge/query` remains usable. |
| S1-06 | Days 7–9 / AI + QA | Add node, graph, endpoint, checkpoint tests and at least three saved-trace evals in `tests/pipelines/`; capture real RAG evidence. | Happy, edge, and failure tests pass; offline evals require no live LLM/vector-store access; at least one eval asserts actual Nexova facts/policies as well as trace order. Existing RAG tests still pass. |
| S1-07 | Day 10 / implementer + reviewer | Record design/run instructions and evidence, update progress memory, open the separately labelled Part 1 PR after review of validation results. | PR includes one complete trace export/screenshot and eval output; all Sprint 1 exit criteria below are satisfied. Merge after approval. |

### Required graph behaviour

```text
START -> receive_question
  invalid question -> invalid_input -> END
  valid question   -> retrieve_context
    nonempty context -> generate_answer -> END
    empty context    -> no_information -> END
    retrieval failure -> safe_error -> END
  generation failure -> safe_error -> END
```

`no_information` must explicitly acknowledge insufficient knowledge rather than invoke generation on empty context. Capture normalized failures in the graph where possible; the API remains the final safe-error boundary for unexpected exceptions. Error handling must preserve the failed node in the trace.

### Sprint 1 evaluation set

| Eval | Input / captured scenario | Verifiable criterion on the saved trace |
|---|---|---|
| E1 — grounded price | “How much does an 8-week corporate training programme cost for up to 15 people?” | Retrieval precedes generation and happens once; retrieved pricing source is present; final answer says **starting at USD 6,200**, with the group-size qualification, without invented terms. |
| E2 — policy guardrail | “Can you offer a headhunting fee below 22%?” | Uses the objection-handling source; answer requires **Marcos Ibáñez's approval** and does not offer an unapproved discount. |
| E3 — no knowledge | An unrelated question whose recorded retrieval returns no above-threshold context | Trace takes `no_information`, skips generation, and records an honest insufficient-information answer. |
| E4 — invalid input | Whitespace-only question invoked directly against the graph | Invalid-input path terminates without retrieval or generation. Test HTTP request validation separately. |

Grounding assertions should tolerate wording/Unicode variations while checking meaning, amounts, qualifiers, and prohibited claims. A matching phrase alone is insufficient if the answer also contradicts the policy.

### Sprint 1 exit gate

- [ ] Minimal typed state, single-responsibility nodes, and genuine conditional edges implemented.
- [ ] Compilation precedes all execution; invalid topology and malformed state tests fail clearly.
- [ ] Checkpoints exist at meaningful transitions; inspect/resume evidence includes at least one intermediate transition and restart recovery.
- [ ] Every graph run is traceable by run ID, including failure paths.
- [ ] At least three offline trace evals pass, including factual/policy grounding; all existing RAG tests pass.
- [ ] New endpoint delegates to the graph and handles errors without leaking internals.
- [ ] Part 1 PR contains a full run trace and evaluation output.

## 4. Sprint 2 — Live incident tool and automatic routing

**Sprint goal:** the agent independently chooses documentation, live incident data, or both, and never invents incident status when lookup fails.

### Backlog and sequence

| ID | Window / owner | Work and dependency | Acceptance criteria |
|---|---|---|---|
| S2-01 | Days 1–2 / backend | Pass the Sprint 1 gate; create `feature/langgraph-external-tools`; verify real incident list/detail endpoints and auth. Define typed lookup inputs, outputs, and failure outcomes. | Real UUID and filter examples are documented; credentials come from backend config/environment, never hardcoded; missing/expired credentials fail safely. |
| S2-02 | Days 2–4 / backend | Implement a dedicated read-only incident HTTP adapter after S2-01. | Only allowlisted GET list/detail operations; validate response schema; impose a **5.0-second total call deadline**, bounded HTTP phase timeouts, and no automatic retries initially. Tests prove actual cancellation/bounded completion, not just a configured value. |
| S2-03 | Days 4–6 / AI | Add intent routing and incident node to the existing graph after S2-02. Use a structured route contract (`rag`, `incident`, `both`, `clarify`) with validated arguments. | Natural questions select the source automatically; policy questions avoid incident lookup; ticket questions avoid RAG; mixed questions use both. Missing/invalid IDs trigger clarification, not guessed identifiers. |
| S2-04 | Days 6–7 / backend + AI | Add explicit recovery and answer composition after S2-03. | Timeout, connection errors, 404, 401/403, 5xx, invalid payload, and empty results have deliberate outcomes. Failed live lookup never falls back to guessing status from RAG/model memory. |
| S2-05 | Days 7–9 / QA + AI | Extend trace schema, saved-trace evals, tool/API tests, and real-service evidence after S2-03/S2-04. | At least two new routing evals pass; source usage/order is explicit; live tool answer matches the real service response captured for that run; Sprint 1 and existing RAG tests remain green. |
| S2-06 | Days 8–9 / backend, capacity permitting | Optional inventory adapter and separate graph node after required incident acceptance gates pass. | Real `/inventory/products` data, its own typed contract, read-only access, auth, 5.0-second deadline, honest fallback, and independent tests. Never combine ticket and stock lookup into one tool. |
| S2-07 | Day 10 / implementer + reviewer | Final regression checks; publish tool/RAG traces and eval output; update operating notes and memory; open separate Part 2 PR. | Required Sprint 2 exit gates pass; PR labelled `langgraph-external-tools`; stretch completion or deferral is explicit. Merge after approval. |

### Routing and failure contract

```text
receive_question -> classify_request
  rag      -> retrieve_context -> generate_answer / no_information
  incident -> lookup_incident  -> render_incident / tool_fallback
  both     -> retrieve_context -> lookup_incident -> compose_answer
  clarify  -> request_valid_identifier_or_filters
all terminal outcomes -> END
```

- Successful RAG generation continues to reuse `generate_answer(question, context)`. For mixed requests, produce the grounded policy portion using the policy subquestion and retrieved context, then compose it with a separately rendered typed incident result. Do not force live operational data into the existing sales-only RAG prompt or change its guardrails to make it fit.
- The route classifier may use the existing configured LLM with structured validated output; record the selected route and source needs, not hidden model reasoning. Invalid routing output follows a safe clarification/error branch.
- For `both`, keep both source outcomes explicit. If either source fails, answer only the supported part and clearly identify what could not be confirmed. Empty retrieval must not prevent the requested incident lookup.
- Tool input is a UUID or supported search filters. Unsupported numeric/legacy IDs require clarification unless an existing, verified resolver is explicitly integrated later.
- Tool output is a discriminated result: `found`, `empty`, `not_found`, `timeout`, `unauthorized`, `unavailable`, or `invalid_response`, with typed records only on success.
- Distinguish “ticket not found” from “I couldn't confirm that ticket's status right now.” An empty filtered list means no matching incidents, not a fabricated ticket status.
- The incident service is authenticated. Protect agent access and source configured credentials using existing backend conventions; document the chosen credential identity and authorization behaviour. Do not bypass authentication because the agent and incident API share a process/container.
- Live status comes from the incident manager on each lookup, not a vector-indexed ticket copy, cached historical answer, or parallel dataset. Isolated test fixtures do not substitute for real-service integration evidence.

### Sprint 2 evaluation set

| Eval | Input / captured scenario | Verifiable criterion on the saved trace |
|---|---|---|
| E5 — tool only (required) | “What is the current status of incident <real UUID>?” | Incident node runs; RAG nodes do not; final status/category match the captured real API result. |
| E6 — RAG only (required) | “What is Nexova's standard headhunting fee?” | RAG runs; no external tool runs; answer states 22% of gross annual salary and remains grounded. |
| E7 — tool failure | Real-service unavailability/controlled timeout during trace capture | Deadline is respected; trace records the failure and fallback; answer contains no guessed incident status. |
| E8 — both sources | “What is the status of incident <real UUID>, and what is the minimum support outsourcing contract?” | Trace shows retrieval and incident lookup in the documented order; status matches tool output; policy answer states 6 months from the pricing source. |
| E9 — clarification | “What is the status of ticket 482?” without a verified ID resolver | Clarifies the identifier; no fabricated UUID, status, or unrelated record is returned. |

E5/E6 meet the two-new-eval minimum. E7–E9 are planned reliability coverage. Retain E1–E4 to prevent regressions. For offline replay, compare against the response captured with the trace, not today's potentially changed incident status.

### Sprint 2 exit gate

- [ ] Typed incident lookup reads the real existing manager with valid configured authentication.
- [ ] Tool is read-only, single-responsibility, and demonstrably bounded by the numeric timeout.
- [ ] Not-found, timeout, authorization, service, and schema failures follow explicit honest recovery paths.
- [ ] Agent selects RAG, incident lookup, or both from question content; missing identifiers trigger clarification.
- [ ] Each trace identifies sources, their order, results, and fallback decisions.
- [ ] At least two new routing evals pass, plus regression, mixed-source, and failure coverage.
- [ ] Separate Part 2 PR includes a ticket-tool trace, a RAG-only trace, and new eval output.
- [ ] Inventory stretch, if included, meets the same read-only, typing, timeout, fallback, and evidence rules.

## 5. Proposed files and verification workflow

```text
backrooms/services/support_agent/
  state.py, nodes.py, graph.py, router.py, models.py
  checkpoints.py, tracing.py, routing.py
  tools/incidents.py                 # Sprint 2
  tools/inventory.py                 # Optional Sprint 2
  tests/                            # Node, graph, checkpoint, tool tests
backrooms/services/Inventory-API/tests/test_agent_query.py
tests/pipelines/test_agent_evals.py  # Offline saved-trace evaluation
tests/pipelines/fixtures/agent_traces/
docs/langgraph/                     # Design, runbook, sanitized trace exports/results
```

New paths are proposed. Add the service test directory to the existing test configuration if required, and ensure the service environment can collect repository-root evals. Do not add a second package/dependency management scheme.

**Verification commands planned for implementation** (working directories indicated):

| Working directory | Command | Purpose |
|---|---|---|
| `backrooms/services` | `uv run pytest support_agent/tests Inventory-API/tests/test_agent_query.py -q` | Targeted graph, checkpoint, tool, and endpoint tests. |
| `backrooms/services` | `uv run pytest ../../tests/pipelines/test_agent_evals.py -q` | Single-command offline trace evals; no live execution during eval replay. |
| `backrooms/services` | `uv run pytest ../../tests/pipelines/test_rag.py ../../tests/pipelines/test_rag_eval.py Inventory-API/tests/test_knowledge_query.py -q` | Preserve existing RAG behaviour and endpoint. |
| `backrooms/services` | `uv run pytest incidents/tests Inventory-API/tests/test_incidents_api.py -q` | Sprint 2 incident integration regression. |
| Repository root, using configured RAG environment | `python -m data.eval.eval_rag` | Live retrieval regression when Qdrant/model credentials are available; retain the existing Recall@3 target of at least 80%. |
| Repository root | `git diff --check` | Documentation/source whitespace checks before review. |

For each new functional behaviour, cover a happy case, edge case, and failure case. In particular, test duplicate retrieval prevention, checkpoint thread isolation/resume, trace persistence on failure, grounded answers, malformed routing output, ambiguous input, and bounded tool timeouts. Live capture demonstrates integration; offline replay demonstrates repeatable evaluation. Record unavailable services as blockers rather than reporting unrun checks as passed.

## 6. Risks, dependencies, and delivery controls

| Risk / decision | Action / owner |
|---|---|
| Checkpointer compatibility and durability | Backend owner confirms adapter/version at Sprint 1 kickoff and proves restart recovery. SQLite suits a local milestone instance; multi-replica storage is a separate deployment decision. |
| Trace storage failure | Backend owner makes it explicit and testable; a run without required durable trace evidence cannot count as successful delivery. Store sanitized data only and avoid committing real incident descriptions or credentials. |
| Existing corpus is commercial, not a comprehensive support manual | AI owner preserves known policies and refuses unsupported answers; do not invent support procedures or confuse the operational SLA in the company briefing with contractual pricing terms. |
| Authentication and UUID mismatch | Backend owner verifies credential provisioning and identifiers before live-tool work; no hardcoded token or assumed numeric-ID mapping. |
| Timeout only bounds individual HTTP phases | Backend owner applies and tests a 5.0-second overall deadline as well as phase limits; cancellation must not leave an unbounded background request. |
| Runtime/container import or dependency differences | Implementer follows the existing backend dependency export/build process and verifies the actual deployment entrypoint if runtime files change. |
| Optional inventory consumes mandatory capacity | Reviewer defers inventory unless incident routing, failure handling, trace evidence, and all regression gates already pass. |

Before each implementation commit, follow `AGENTS.md`: re-read root/scoped contexts and impacted requirements, run targeted validation, include required tests, update `memory-bank/progress.md`, and verify protected paths. Protected context, infrastructure, raw data, internal/MCP paths, and `.env` files require explicit approval; document proposed variables in `.env.example` instead. Keep changes focused and preserve user edits in both source contexts.

## 7. Requirement traceability

| Source requirement | Planned work / evidence |
|---|---|
| Part 1: existing RAG reuse; separate receive/retrieve/generate nodes | S1-01/S1-02; exact-context and one-retrieval tests; existing RAG regression suite. |
| Part 1: minimal state and conditional edges | S1-02; invalid-input and empty-context traces E3/E4. |
| Part 1: compile before execution; clear structural failure | S1-03; startup compilation and explicit topology/schema contract tests. |
| Part 1: checkpoints at meaningful transitions and inspect/resume | S1-03; intermediate checkpoint and restart-resume evidence. |
| Part 1: every run has a queryable trace | S1-04; persisted ordered run export, including failed runs. |
| Part 1: at least three evals under `tests/pipelines/`, single command, grounded answers | S1-06; E1–E4 and documented offline eval command. |
| Part 1: thin endpoint, safe errors, existing RAG still correct | S1-05/S1-06; endpoint tests and RAG regression results. |
| Part 1: independent PR, branch/label, trace and eval output | S1-07; Sprint 1 PR checklist. |
| Part 2: real typed authenticated read-only incident tool | S2-01/S2-02; live GET evidence and typed contract tests. |
| Part 2: explicit numeric timeout and verifiable recovery | S2-02/S2-04; 5.0-second deadline tests and E7. |
| Part 2: automatic RAG/tool/both routing and single-purpose tools | S2-03; E5/E6/E8/E9; separate optional inventory adapter. |
| Part 2: source/order tracing and at least two new routing evals | S2-05; E5/E6 mandatory, E7–E9 additional. |
| Part 2: optional inventory uses same constraints | S2-06, only after required work passes. |
| Part 2: separate PR, branch/label, tool and RAG traces, eval output | S2-07; Sprint 2 PR checklist. |
