# Progress

# AI pitch kit — talking points, demo prompts, HTML visual guides (2026-12-08)

Scope changed:
1. `docs/pitch/pitch-talking-points.md` (new) — timed 5-minute script mapped to the `ai-pitch.md` rubric (hook, problem, solution + demo, engineering decisions, Q&A scaffolds), grounded in `CONTEXT.md`.
2. `docs/pitch/demo-prompts.md` (new) — `/assistant` prompt pack with expected results, on-camera narration, and live-data fallbacks.
3. `docs/pitch/visuals/` (new) — `base.css`, `index.html`, `agent-architecture.html`, `agent-flow.html`, `tech-stack.html`, `demo-storyboard.html` (standalone 16:9, no build step).

What changed:
1. Captured the confirmed pitch direction: hero system is the first-line support agent (`uis/backoffice` → `/assistant`); visuals are audience-facing 16:9 slides; content in English; Q&A left as fill-in scaffolds.
2. The script uses real Nexova facts (30 support agents under Roberto Díaz; ~48h resolution vs a 24h SLA; ~40% deflection target; Spain/Miami, bilingual) and each rubric acceptance item is tracked in a checklist.
3. Demo prompts map to captured evidence: RAG price ($6,200), policy guardrail (22% / Marcos Ibáñez), live inventory (Ergonomic mouse, 30 units at Valencia), incident status (captured UUID), clarification (ticket 482), the approval-gated memory cycle, guardrail blocks, and an optional multi-source compose.
4. Visuals reuse the live backoffice palette (navy/ink/teal/mint/orange) so they sit beside the product without a clash; the storyboard is keyboard-navigable with a progress bar and print-to-PDF.
5. Audience-facing revision (same day): the visuals address the viewer, not the presenter. Presenter cues, timings, checklists, Q&A scaffolds, and internal doc/file references were removed from the HTML; `demo-storyboard.html` was rewritten as a five-capability walkthrough with example question/answer exchanges (grounded answers, live lookups, memory with permission, honest limits, scope). The two markdown files remain the private presenter script.
6. `index.html` now opens with the first talking point as an audience visual: the 48h-actual vs 24h-committed SLA gap (a proportional bar with the overrun highlighted), the "no central knowledge base" fact, and the one-line solution — followed by the four system views.

UI skills applied (AGENTS.md §6; docs-level visual work): `frontend-design` (palette derived from the product, one memorable element per deck, no templated card grid or all-caps eyebrows), `accessibility` (`lang`, landmarks, skip links, visible `:focus-visible`, 44px targets, reduced-motion, print rules). This sits outside `uis/**` but the same standards were applied to the authored visuals.

Validation performed:
1. All HTML asset/link references resolve (`base.css`, the four pages, and the `#main`/`#hub` anchors); the storyboard contains 5 slides and every JS-referenced id (`progress`, `counter`, `live`, `prev`, `next`) exists.
2. Documentation/HTML-only change: `.agents/rules/test-coverage.md` exceptions #1 (documentation) and #2 (CSS/visual presentation) apply; no application tests were run because no functional code changed.

Remaining risks / notes:
1. Stock and incident sample values come from the 2026-12-05 fixtures; the prompt pack includes live-data fallbacks and says to re-capture a real UUID from `/incidents` before recording.
2. Q&A answers are intentionally fill-in scaffolds; the presenter supplies personal details.
3. No protected path was modified; no git commit was performed.

# OWASP Top 10:2025 audit and critical remediation (2026-12-09)

Scope changed:
1. `docs/owasp-audit/owasp-top10-audit.md` (new) — full audit report: scope/inventory mapping, server/network baseline, OWASP Top 10:2025 + LLM 2026 + Agentic 2026 matrices, findings, remediation log, verification, residual risks, GDPR/FIPA/FCRA mapping.
2. `docs/owasp-audit/evidence/` (new) — before/after live probes, prompt-injection test, server hardening, test runs, dependency audit.
3. Backend access control — bearer auth added to `POST /knowledge/query`, `GET /inventory/products|products/{id}|orders`, all analyzer endpoints, and `GET /telemetry/report`; analyzer filename reduced to basename and logged with `%r`; frontend analyzer client uses `authorizedFetch`.
4. Registration — `POST /users` is invite-only via `REGISTRATION_INVITE_CODE` (constant-time compare; closed with 403 when unset). `UserCreate` accepts a non-persisted `invite_code`; the backoffice register page collects it; shared test fixtures and registration tests updated.
5. Telemetry — `MAX_EVENTS_PER_BATCH=500`; oversized batches return 422.
6. RAG — `data.pipelines.rag.query()` now wraps retrieved context as untrusted data by default; direct endpoint also requires auth.
7. Frontend dependencies — both Next.js apps upgraded from 16.3.0 to 16.5.1 (`eslint-config-next` aligned), lockfiles refreshed, UI container rebuilt with fresh anonymous volumes.
8. Config — `docker-compose.yml` binds Redis/Qdrant/Prefect/Flower/Keycloak to `127.0.0.1`, re-enables Flower API auth, and requires `KC_BOOTSTRAP_ADMIN_PASSWORD` (fail-closed). `.env.example` documents the invite code and required Keycloak password.
9. Headers — `backrooms/services/security_headers.py` added to all FastAPI apps; baseline headers/HSTS opt-in added to both Next configs.
10. MCP identity — `mcps/nexova-tools-mcp/keycloak/realm-nexova.json` now uses `${env.MCP_AGENT_CLIENT_SECRET}` and read-only default scopes; `mcps/nexova-tools-mcp/keycloak/rotate-agent-secret.py` (new) and a one-shot `keycloak-init` Compose service rotate the secret through the Admin API and verify the token; `docker-compose.yml` requires the secret and waits for initialization.

What changed:
1. The three Critical findings are fixed: public self-registration no longer grants access; Next.js critical RCE advisories are gone; infrastructure control planes are no longer published on all interfaces and Keycloak no longer defaults to admin/admin.
2. Three High unauthenticated-service findings (RAG, inventory reads, analyzer) and one Medium unauth telemetry report are fixed; authenticated staff access still works (live 200s).
3. H-04 is fixed. The tracked realm now contains only `${env.MCP_AGENT_CLIENT_SECRET}` (no working credential), `nexova-agent` defaults to `incidents:read` + `inventory:read`, and a one-shot `keycloak-init` Compose service runs `rotate-agent-secret.py` after the realm import to apply the real secret through the Keycloak Admin API and verify the token. Verified: new secret 200, old dev secret 401, granted scopes read-only, MCP `create_incident` 403 `insufficient_scope`.
4. The one-time permission was used to persist `KC_BOOTSTRAP_ADMIN_PASSWORD`, `REGISTRATION_INVITE_CODE`, and `MCP_AGENT_CLIENT_SECRET` in `.env`; runtime copies are in `backrooms/services/.runtime/` (gitignored). Invite-gated registration was verified live: 403 without code, 201 + login + inventory 200 with code; the temporary account was deleted.
5. Keycloak was recreated with a strong random bootstrap password; Compose now fails closed without it. `docker compose config -q` passes with `.env`.

Validation performed:
1. Full backend suite from `backrooms/services`: `.venv/Scripts/python.exe -m pytest -q` → 808 passed.
2. Targeted changed-surface suite → 108 passed; guardrail suites → 87 passed; RAG query tests → 3 passed.
3. Frontend: `npx jest --runInBand` → 292 passed across 35 suites; backoffice and website `npm run build` and `npm run lint` clean; backoffice `tsc --noEmit` clean.
4. Dependency audit: `npm audit --omit=dev` → 0 vulnerabilities in both apps; live UI container reports Next 16.5.1; `uv lock --check` OK in root, backend, and MCP projects.
5. Live after-probes: all five protected endpoints return 401 unauth and 200 with a valid token; registration returns 403 without an invite; security headers present on 3000/3001/8000/8001; Flower API 401; `docker compose config -q` fails closed without the Keycloak password and passes with it.
6. Protected paths `mcps/**` and `.env` were modified with the user's explicit one-time permission for H-04 and env persistence. `infra/**`, `data/raw/**`, and `CONTEXT.md` were untouched. No git commit was performed.

Remaining risks / notes:
1. Production still needs TLS/reverse proxy, host SSH/non-root/firewall evidence, LLM rate/cost budgets, security-event logging/alerting, RFP role separation (H-07), and untracking/rotating the dev user store (H-08).
2. Application ports 3000/3001/8000/8001/8002 remain published for development; MCP 8100 remains published but is OAuth-protected.
3. `REGISTRATION_INVITE_CODE` must be set in `.env` before onboarding staff; without it, all public registration is closed by design.
4. The audit report records accepted limitations: no CV scoring API exists to run the white-text CV test; the RAG corpus is the company knowledge base, not a candidate database.
5. H-08 (new): `backrooms/services/Supply_directory_API/suppliers_db.json` is tracked by git and contains real development-user PII plus a bcrypt hash. Untrack it, add it to `.gitignore`, rotate the exposed password, and treat the hash as compromised; removing it from the current tree does not erase history.

# Real-time RFP notifications (RTS-1, required event only) (2026-12-08)

Scope changed:
1. `backrooms/services/realtime/` (new) — `events.py` (Redis Stream publish/read, payload builder, id helpers, replay-gap reasons), `router.py` (`GET /events`, JWT, Last-Event-ID replay), `tests/test_events.py`.
2. `backrooms/services/Inventory-API/main.py` — mounts the realtime router. `backrooms/services/pyproject.toml` — `realtime/tests` testpath + coverage source. New `Inventory-API/tests/test_realtime_api.py` covers headers/auth/event/replay/gaps/keep-alive.
3. `data/pipelines/rfp_intake/graph.py`, `flow.py` — optional `on_valid_rfp` callback fires once in `orchestrate`, after classification/metadata, before department workers; callback exceptions are logged and swallowed.
4. `backrooms/services/rfp/runner.py` — publishes `rfp_ticket_created` from the Celery worker with the seven briefing fields; `rfp/tests/test_rfp_graph.py` and `test_runner.py` cover timing, discard, and failure isolation.
5. `uis/backoffice/lib/realtime.ts` (new) — fetch + `ReadableStream` SSE parser, progressive backoff, Last-Event-ID cursor, dedupe/merge helpers. `hooks/useRealtimeEvents.ts` (new) owns the connection. `lib/auth/client.ts` passes `AbortError` through without network-failure telemetry.
6. `uis/backoffice/app/rfp/page.tsx`, `components/rfp/RfpTicketList.tsx`, `components/rfp/RfpRealtimeNotice.tsx` (new), `app/globals.css`, `lib/rfp.ts` — live ticket row + accessible notice, connection status, replay-gap list refresh, merge instead of full refetch per event. `lib/__tests__/realtime.test.ts` (new) and `auth-client.test.ts` cover parsing/backoff/dedupe/abort.
7. Docs/config — `docs/realtime-sse/design.md` (architecture, wire contract, recovery, fan-out/50-viewer and SSE-vs-WebSocket answers, manual curl verification); `.env.example` realtime settings.

What changed:
1. A valid RFP emits `rfp_ticket_created` while its ticket is still `analyzing`, after the classifier accepts it and metadata/`departments_needed` are available, before any department work. Invalid documents never notify.
2. The event bus is a Redis Stream (`nexova:realtime:events`, ~1000 retained) shared by the Celery worker (sync XADD) and the API (async XREAD), so multi-process deployments and N viewers stay consistent.
3. `GET /events` authenticates with the existing JWT, uses FastAPI 0.141's built-in SSE response (text/event-stream, no-cache, X-Accel-Buffering, 15 s `: ping`), and replays after `Last-Event-ID`. Trimmed/empty/invalid/ahead cursors emit a `replay_gap` control event so the client refetches the list; the gap frame has no id.
4. The frontend sends Authorization + Last-Event-ID via fetch (not EventSource), reconnects with exponential backoff + jitter, stops on 401/abort, buffers events during the initial list load, and dedupes by `ticket_id`. A server row that already advanced past `analyzing` is never downgraded.
5. Notifications are visually distinct (orange notice strip + highlighted row + "New — needs processing") and no full list refetch happens per event; the existing selected-ticket poller is unchanged.
6. Optional support-escalation event was explicitly dropped by the user; no Incident/Celery-beat work was added.

UI skills applied (AGENTS.md §6): `frontend-design` (notice strip reuses the RFP palette and hierarchy), `reusable-ui-components` (`RfpRealtimeNotice` is a focused presentational component; merge/parse logic stays in `lib`), `accessibility` (`role="status"`/`aria-live="polite"`, native buttons, visible focus, no motion), `vercel-react-best-practices` (stable refs for callbacks, functional state updates, no new data library). Next 16 server/client-components and data-fetching docs were read before the UI edits.

Validation performed:
1. Backend targeted: `realtime/tests`, `Inventory-API/tests/test_realtime_api.py`, `rfp/tests/test_rfp_graph.py`, `rfp/tests/test_runner.py` → 34 passed.
2. Full backend suite from `backrooms/services`: `./.venv/Scripts/python.exe -m pytest -q` → 754 passed.
3. Root pipeline suite: `uv run pytest -q` → 169 passed.
4. Frontend: `npx jest --runInBand` → 206 passed across 22 suites; `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` clean; `npm run build` compiled and generated `/rfp`.
5. Tests assert the exact seven-field `rfp_ticket_created` payload, 401 without a JWT, `text/event-stream` + `no-cache` + `X-Accel-Buffering`, Last-Event-ID replay, every `replay_gap` reason, keep-alive `: ping`, parser chunk boundaries/CRLF/comments, backoff sequence, abort, and no duplicate rows.
6. No protected path was modified (`.env`, `data/raw` source, `infra`, `mcps`, `internal`, `CONTEXT.md` untouched). No git commit was performed (left to the developer).

Remaining risks / notes:
1. Redis is required for delivery. If publishing fails, intake still succeeds and the ticket is visible on the next list load; the notification itself is not recovered (at-most-once publish).
2. The stream keeps ~1000 events; older notifications are recovered via the client list refetch after `replay_gap`, not by replay.
3. Reprocessing a failed ticket may re-emit; the UI dedupes by `ticket_id`.
4. FastAPI's built-in SSE behavior is version-specific; `requirements.txt` pins `fastapi==0.141.1` (no new dependency was added).
5. Live Docker/browser verification (upload, curl reconnect, DevTools offline/online) is documented in `docs/realtime-sse/design.md` and remains a manual step for the PR evidence.

# RFP approval & completion — Milestone 9 Part 3 (2026-12-08)

Scope changed:
1. `data/pipelines/rfp_approval/` (new) — `settings.py`, `state.py`, `decisions.py`, `arbitration.py`, `final_document.py`, `graph.py`, `flow.py`, `progress.py`, `__init__.py`, `README.md`.
2. `backrooms/services/rfp/` — `checkpointer.py` (new, PostgresSaver/psycopg3 with MemorySaver fallback); `status.py` (`waiting_for_approval`, `done`, approval run states, transitions); `models.py` (`rfp_approval_runs`, `rfp_approval_tasks`, `rfp_approval_decisions`, `rfp_final_documents`); `storage.py` (CRUD/reset/final-doc idempotency); `service.py` (start/decision/finalize/approval_state); `runner.py` (`run_approval`, `resume_approval`, Part 2 auto-start); `router.py`/`schemas.py` (approval/start/decision/final-document/detail endpoints); `dispatch.py`.
3. `backrooms/services/task_queue/rfp_tasks.py` — `nexova.run_rfp_approval` and `nexova.resume_rfp_approval` (1800 s/1740 s, retry/backoff) + checkpointer warm-up.
4. Auth — TinyDB users now carry `department_ids` and `is_arbiter`; admin `GET/PUT /users[/{id}]/approval-access`; `/auth/me` exposes them; seeded owner identities via `scripts/seed_rfp_approvers.py`.
5. UI — `lib/rfp.ts` approval types/status/polling/clients; `lib/approvers.ts`; `RfpApprovalPanel.tsx` (approval cards, arbitration, feedback, trace, final document); `RfpTicketDetail`/page/list integration; `/admin/approvers` admin page + nav; `globals.css`; Jest coverage.
6. Tests — root arbitration/decision/final-document suites; backend graph/runner/storage/service/API/Celery/auth suites; full Parts 1→3 `scripts/run_rfp_approval_e2e.py`.
7. Docs/config — `docs/rfp-approval/design.md` + evidence, package/folder READMEs, `.env.example`, `requirements.txt` (Postgres checkpointer deps).

What changed:
1. The approval graph uses one compiled per-department branch subgraph per `Send` task (validated against LangGraph 1.2.25: a flat parent loop loses `Send` payload state). Each branch has its own interrupt; resuming B leaves A pending with its original interrupt id; a revision re-interrupts with a new id.
2. `await_approval` calls `interrupt()` before any state write/callback; the runner reads pending interrupts from `graph.get_state`, persists stable ids/payloads in `rfp_approval_tasks`, and moves the ticket to `waiting_for_approval` only when real interrupts exist.
3. Durable production checkpoints use `langgraph-checkpoint-postgres` + psycopg3 (`autocommit`, `dict_row`, `prepare_threshold=None`) on thread `rfp-{ticket_id}:approval:{approval_run_id}`; tests/E2E inject `MemorySaver`.
4. Deterministic arbitration implements the three BRIEFING triggers (`currency-mismatch`, `support-sla-missing`, `ttc-vs-training-window`) with fixed arbiters, structured commitments/text extraction, and a final aggregate safety check. No LLM voting.
5. Rejection/request-changes regenerate through the Part 2 generator/evaluators with feedback, re-run arbitration, and re-interrupt; `RFP_APPROVAL_MAX_ITERATIONS` (default 3) caps the loop. Exhaustion marks the section/ticket `needs_human_review` and stores no final document.
6. The static `finalize_document` join runs once after all branches end and only emits a document when every active department approved and BRIEFING §5 re-validation passes. The final document is assembled deterministically (no LLM), stores currency/sections/generated_at, and moves the ticket to `done`.
7. Every node writes `{event_id, node, agent, department_id, revision, input, output, timestamp, status}`; the reducer dedupes replay, the runner merges branch trace and `interrupt:<id>` wait events, and the API exposes the ordered trace.
8. Decisions are audited in `rfp_approval_decisions` with approver user id/name/email, action, feedback, revision round, trigger ids, and interrupt id. The API requires department assignment (or the arbiter flag), claims the run with `active_resume_decision_id`, and enqueues the resume instead of invoking the graph in HTTP.
9. Part 2 auto-starts Part 3 after persisting its handoff (env-controlled); the manual retrigger is `POST /rfp/tickets/{id}/approval`. Enqueue failures mark the approval run failed while preserving the Part 2 handoff.

UI skills applied (AGENTS.md §6): `frontend-design` (approval cards aligned with the existing RFP visual language), `reusable-ui-components` (`RfpApprovalPanel`/`ApprovalCard`/`TraceTimeline`/`FinalDocumentPanel`), `accessibility` (labelled feedback fields, text statuses, aria-live/alert, focus-visible inherited), `vercel-react-best-practices` (derived state, stable callbacks, no new data library). Bundled Next 16 server/client-component and data-fetching docs were read before the UI edits.

Validation performed:
1. Root pipeline suite: `uv run pytest -q` → 169 passed (includes 27 Part 3 arbitration/decision/final-document tests).
2. Full backend suite: `uv run pytest -q` from `backrooms/services` → 729 passed.
3. Targeted Part 3 suites: graph (9), runner (3), storage (3), service (4), API (11), Celery (4), checkpointer selection (2), auth/users (126 total auth suite).
4. Reproducible full Parts 1→3 E2E: `PYTHONPATH="../.." uv run python ../../scripts/run_rfp_approval_e2e.py` → exit 0; ticket `done`, approval state `succeeded`, EUR final document with `seleccion` + `capacitacion`, trace nodes prepare/arbitrate/interrupt/await/record/finalize. Evidence: `docs/rfp-approval/evidence/e2e-output.txt`.
5. Frontend: `npx jest --runInBand` → 185 passed across 21 suites; `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` clean; `npm run build` generated `/rfp` and `/admin/approvers`.
6. `docker compose config -q` passed. Dependencies added with `uv add langgraph-checkpoint-postgres "psycopg[binary]"`; `requirements.txt` regenerated with the documented `uv export` command. Rebuilt/recreated `inventory-api` and `celery-worker`; the new `/rfp/.../approval` and `/final-document` routes appear in OpenAPI, and both prefork workers initialize the Supabase Postgres checkpointer after adding a cross-process advisory lock around `PostgresSaver.setup()` (the first restart exposed a migration unique-key race). Evidence: `docs/rfp-approval/evidence/live-smoke.md`.
7. No protected path was modified (`.env`, `data/raw` source, `infra`, `mcps`, `internal`, `CONTEXT.md` untouched). No git commit was performed (left to the developer).

Remaining risks / notes:
1. Supabase's transaction pooler may reject `PostgresSaver.setup()`; use a direct/session `RFP_APPROVAL_CHECKPOINT_URL` if it does. Startup logs the failure and approval tasks fail truthfully.
2. Cross-branch live revisions are not visible to sibling branches; arbitration uses the frozen snapshot and the final aggregate re-check.
3. The approver audit displays the authenticated email unless a profile name is available; user id/email are authoritative.
4. `RFP_APPROVER_SEED_PASSWORD` and any generated dev password must not be committed; restore `suppliers_db.json` after a live seed demo.
5. Re-running approval after the cap starts a new run (new thread); old runs remain for audit.
6. LLM revisions remain probabilistic; deterministic arbitration, strict decision validation, the revision cap, and `needs_human_review` keep the ticket truthful.

# RFP response generation & evaluation — Milestone 9 Part 2 (2026-12-08)

Scope changed:
1. `data/pipelines/rfp_response/` (new) — `settings.py`, `models.py`, `progress.py`, `prompts.py`, `compliance.py`, `evaluators.py`, `generators.py`, `knowledge.py`, `state.py`, `graph.py`, `flow.py`, `README.md`.
2. `backrooms/services/rfp/` — `status.py` (Part 2 statuses/run states/transitions), `models.py` (`rfp_response_runs`), `storage.py` (run CRUD, per-section updates/reset, atomic final persistence, schema), `service.py` (handoff builder, start/finalize/fail run, `response_state`, reprocess hardening), `progress.py` (new DB progress sink), `runner.py` (`run_response` + auto-start), `dispatch.py` (`enqueue_response`), `schemas.py`/`router.py` (trigger endpoint, response fields, response_state, Part 2 staleness).
3. `backrooms/services/task_queue/rfp_tasks.py` — `nexova.generate_rfp_response` (1800 s/1740 s).
4. `uis/backoffice/lib/rfp.ts`, `app/rfp/page.tsx`, `components/rfp/RfpTicketDetail.tsx`, `RfpTicketList.tsx`, `app/globals.css`, `lib/__tests__/rfp.test.ts` — generate/retry action, draft + evaluation rendering, provisional badges, response-state-aware polling.
5. Tests: `tests/pipelines/test_rfp_response_{generators,evaluators,compliance}.py`; `rfp/tests/test_rfp_response_{graph,service,storage,runner}.py`; `Inventory-API/tests/test_rfp_response_api.py`; `task_queue/tests/test_rfp_response_tasks.py`; `rfp/tests/conftest.py` auto-start isolation.
6. Docs/config: `docs/rfp-response/design.md`, `data/pipelines/rfp_response/README.md`, `data/pipelines/README.md`, `data/pipelines/rfp_intake/README.md`, `.env.example`.

What changed:
1. Part 2 consumes only `rfp_intake.handoff.v1` — no PDF/Markdown re-read. Each active department has its own generator; a section subgraph runs `generate -> 3 parallel evaluators -> aggregate` and retries only that section with rule-anchored feedback.
2. Readability is deterministic (`py-readability-metrics` + word/sentence proxies); relevance is deterministic coverage plus one LLM review (an evaluator outage becomes `needs_human_review`, not a generator retry); compliance is deterministic against `RPF-BRIEFING.md` §5 plus no-invented-volume traceability.
3. The iteration limit (default 3) is per section. Exhausted sections keep the last draft + `EvaluationResult`, are marked `needs_human_review`, and remain in the `rfp_response.handoff.v1` Part 3 handoff.
4. A `rfp_response_runs` row is created per run; multiple runs are retained. Run state (`queued/running/succeeded/needs_review/failed`) is authoritative for API `response_state`, resolving the `under_evaluation` ambiguity.
5. Part 1 auto-starts Part 2 after `intake_complete` (`RFP_RESPONSE_AUTO_START`, default on) and enqueues `nexova.generate_rfp_response`; enqueue failure marks the ticket/run `failed` but preserves the intake handoff for retry. Manual retry is `POST /rfp/tickets/{id}/response`.
6. Drafts/evaluations persist in the reserved `rfp_department_sections` columns; the progress sink updates drafts/evals and moves `drafting ↔ under_evaluation` in real time. Final persistence writes sections, run state, handoff, and ticket status atomically.
7. KB grounding is optional and graceful. Because the KB lacks the 90-day guarantee/24h SLA and its prices are USD-only, those clauses are fixed prompt/compliance rules; Spain amounts are marked "to be confirmed in EUR" instead of converting currencies or inventing FX.
8. UI skills applied (AGENTS.md §6): `frontend-design`, `reusable-ui-components`, `accessibility` (text pass/fail labels, aria-live/alert, focus-visible, disabled busy state), `vercel-react-best-practices` (derived state, functional callbacks, no new data library). Next 16 client-component docs were read before edits.
9. No new dependencies; no protected path was modified (`.env`, `data/raw` source, `infra`, `mcps`, `internal`, `CONTEXT.md` untouched). Live upload artifacts under `data/raw` are the approved runtime exception.

Validation performed:
1. Root pipeline suite: `uv run pytest -q` → 142 passed (includes 27 new Part 2 generator/evaluator/compliance tests and Part 1 regression).
2. Full backend suite (activated `backrooms/services/.venv`): `PYTHONPATH="../..;.." pytest -q` → 688 passed.
3. Focused backend Part 2 suites: `rfp/tests` (62 passed), `task_queue/tests/test_rfp_response_tasks.py` (3), `Inventory-API/tests/test_rfp_response_api.py` (10).
4. Frontend: `npx jest --runInBand uis/backoffice/lib/__tests__/rfp.test.ts` → 15 passed; full `npx jest --runInBand` → 176 passed across 20 suites; `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` clean; `npm run build` generated `/rfp`.
5. Deterministic BRIEFING-anchored failure covered: Spain + USD + 10 business days → `compliance.pass == false` with `currency-by-hq`, `exec-search-min-15-business-days`, and `satisfaction-guarantee-90d`.
6. Live Docker/real-LLM verification completed against the three briefing PDFs:
   - `nexova-request-1.pdf` (Vantex, Spain/EUR, `seleccion`+`capacitacion`) → `complete`; `seleccion` passed in 1 iteration, `capacitacion` in 3; EUR only, 90-day guarantee present, >=15-business-day executive-search delivery.
   - `nexova-request-2.pdf` (NubeSoft, Miami/USD, `soporte`) → `complete`; passed in 2 iterations with explicit 24-hour response SLA and USD pricing.
   - `nexova-request-3.pdf` → `discarded` as an ATS vendor pitch; no response run created.
   - Evidence (run ids, excerpts, failing fixture): `docs/rfp-response/evidence/live-smoke.md`.
7. The live run exposed and fixed two calibration issues: English Flesch formulas are now applied only to English sections (non-English sections use word/sentence proxies), and pricing-tier ("up to 15 people") / volume-only price-basis wording is no longer flagged as an invented volume or unpriced currency amount. The final Vantex re-run passed both sections.
8. `docker compose config -q` passed; the live API exposed `POST /rfp/tickets/{id}/response`; `rfp_response_runs` was created in the live database.
9. A temporary smoke-test app user was created through the normal registration API for live calls and deleted afterwards; `suppliers_db.json` is unchanged.

Remaining risks / notes:
1. The milestone PR still needs one passing and one failing section in the description; the live evidence file plus the deterministic fixture provide both.
2. LLM output remains probabilistic; strict evaluation, one JSON repair retry, per-section limits, and operational `failed` handling keep the ticket truthful.
3. `under_evaluation` is both an in-progress and a successful terminal status; consumers must read `response_state`/the run row, not ticket status alone.
4. Re-running from `under_evaluation` success is intentionally rejected; only `not_started`, `needs_human_review`, and retryable `failed` states expose the action.
5. `RFP_RESPONSE_CLIENT_DENYLIST` defaults empty; the anonymization rule is only authoritative for configured client names (the heuristic is a warning-style guard).
6. No commit was performed (left to the developer).

# RFP intake & routing — Milestone 9 Part 1 (2026-12-07)

Scope changed:
1. `backrooms/services/rfp/` (new) — `models.py`, `storage.py`, `db.py`, `service.py`, `schemas.py`, `dispatch.py`, `router.py`, `runner.py`, `status.py`.
2. `data/pipelines/rfp_intake/` (new) — dedicated `nexova_rfp_intake` LangGraph: classifier, metadata extractor, orchestrator, department workers, synthesizer, MarkItDown PDF conversion, readability metrics, handoff contract, README.
3. `backrooms/services/task_queue/rfp_tasks.py` (new) + `celery_app.py` — `nexova.process_rfp_intake` task with 900 s/840 s limits and worker-start schema bootstrap.
4. `backrooms/services/Inventory-API/main.py`, `database.py` — included `/rfp` router and RFP table creation.
5. `uis/backoffice/app/rfp/page.tsx` (new), `components/rfp/*` (new), `lib/rfp.ts` (new), `lib/__tests__/rfp.test.ts` (new), `BackofficeShell.tsx`, `app/globals.css` — upload UI, ticket queue, live polling, Salesforce-facing summary and department owner cards.
6. `scripts/reprocess_rfp.py` (new) — requeue or inline-run failed/discarded/stale tickets (false-negative recovery).
7. Tests: `tests/pipelines/test_rfp_{classifier,worker,orchestrator,extract,readability}.py`, `backrooms/services/rfp/tests/*`, `Inventory-API/tests/test_rfp_api.py`, `task_queue/tests/test_rfp_tasks.py`.
8. `docs/rfp-intake/design.md`, `data/pipelines/README.md`, `.env.example`, `.gitignore`, root `pyproject.toml` test glob, backend `pyproject.toml` test paths/coverage, `Dockerfile`, `docker-compose.yml`.

What changed:
1. `POST /rfp/tickets` validates the PDF (extension, size, magic bytes), stores it under `data/raw/rfp/<ticket_id>/original.pdf`, creates an `analyzing` ticket, enqueues Celery with `task_id=ticket_id`, and returns `202`; staging/enqueue failures mark the ticket `failed` and return `503`.
2. The Celery runner converts the PDF to Markdown (MarkItDown) and persists `markdown_path` before invoking the dedicated graph. The graph classifies the document, extracts metadata/readability, orchestrates only the requested departments, fans out via LangGraph `Send` with metadata + department-only extracts, and synthesizes a Sales-facing summary.
3. Classifier rejects non-RFPs as `discarded` with an auditable reason; malformed LLM output yields `failed`, never an automatic discard. `scripts/reprocess_rfp.py` recovers false negatives.
4. Workers cannot invent volumes: every emitted number must appear in the metadata/extracts, otherwise one correction retry runs and then `failed`; missing figures become `open_questions`.
5. `intake_complete` persists `rfp_metadata`, `rfp_department_sections`, and a versioned `rfp_intake.handoff.v1` payload containing `ticket_id`, metadata, department owners/key aspects, and synthesis for Part 2.
6. Part 1 writes only `analyzing`, `discarded`, `intake_complete`, plus the documented operational `failed` escalation status. `waiting_for_approval` is never written.
7. Polling reads PostgreSQL only; Celery's expiring result backend is never used. `GET /rfp/tickets/{id}` exposes `is_stale` for analyzing tickets older than `RFP_STALE_AFTER_MINUTES`.
8. Docker Compose now mounts `./data` writable for `inventory-api` and adds it to `celery-worker`; the Dockerfile bakes NLTK Punkt data for readability. Dependencies were added with `uv add "markitdown[pdf]" py-readability-metrics` and `requirements.txt` was regenerated.

UI skills applied (AGENTS.md §6): `frontend-design`, `reusable-ui-components`, `accessibility` (native controls, labels, focus-visible, aria-live/alert, 24px targets), `vercel-react-best-practices` (no new data library, derived state, stable callbacks). Relevant Next 16 client-component/data-fetching docs were read before implementation.

Validation performed:
1. Full backend suite from `backrooms/services`: `uv run pytest -q` → 644 passed.
2. RFP backend/API/task suites: `uv run pytest rfp/tests task_queue/tests/test_rfp_tasks.py Inventory-API/tests/test_rfp_api.py -q` → 41 passed.
3. Root-env agent suites: `uv run pytest tests/pipelines/test_rfp_*.py -q` → 29 passed.
4. Frontend: `npx jest --runInBand uis/backoffice/lib/__tests__/rfp.test.ts` → 9 passed; full Jest → 170 passed across 20 suites.
5. `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` in `uis/backoffice` clean; `npm run build` generated `/rfp`.
6. `docker compose config -q` passed; `scripts/reprocess_rfp.py --help` imports and renders.
7. Real-LLM smoke run against the three briefing PDFs:
   - `nexova-request-1.pdf` → `intake_complete`, `spain`/`EUR`, departments `seleccion` + `capacitacion`, volumes 5 roles / 40 participants, owners Javier Almeida / Elena Vargas.
   - `nexova-request-2.pdf` → `intake_complete`, `miami`/`USD`, department `soporte`, 12 agents / 24/7, owner Roberto Díaz.
   - `nexova-request-3.pdf` → `discarded` as a HireStream ATS vendor pitch.
   The first real run exposed reasoning-token truncation under the original worker token budget; per-agent budgets were raised and the JSON client now expands its retry budget when a response is truncated.

Remaining risks / notes:
1. The official sample PDFs are currently untracked at the repository root, not under `rfp-requests/nexova/`; the user supplies them and manual UI E2E still needs the running stack (`docker compose up -d --build inventory-api celery-worker ui`).
2. `data/raw/**` is a protected path; runtime uploads to `data/raw/rfp/` are the milestone-mandated exception explicitly approved with this plan. The folder is gitignored and no seed files were touched. `.env` files were not modified.
3. LLM output remains probabilistic; strict schemas, one repair retry, numeric traceability, and `failed` escalation keep the ticket truthful, but a model outage can still require `scripts/reprocess_rfp.py`.
4. Long pipelines rely on the per-task 900 s/840 s Celery limits; a hard SIGKILL leaves the ticket visibly stale until an operator requeues it.
5. UI work must keep reading the relevant `.agents/skills/*/SKILL.md` before future edits under `uis/**`.
6. No protected path was modified beyond the approved runtime uploads; no commit was performed (left to the developer).

# AGENTS.md — mandatory UI skill discovery (2026-12-07)

Scope changed:
1. `AGENTS.md` — new section 6 requiring `.agents/skills/` discovery before work under `uis/**`, with a task-to-skill mapping and recording rules.

What changed:
1. UI work must read the relevant `SKILL.md` before editing, apply its acceptance criteria, record which skills were applied (or why none applied) in this file, and treat skill guidance as non-authorization for protected paths.
2. Mapping covers `frontend-design`, `reusable-ui-components`, `accessibility`, `vercel-react-best-practices`, `core-web-vitals`, `performance`, `seo-audit`, `agent-chat-ui`, and `nexova-milestone-audit`.

Validation performed:
1. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1: no functional behaviour changed, so application tests were not run.
2. Confirmed every skill name in the mapping matches a current folder under `.agents/skills/`.

Remaining risks / notes:
1. Section 6 must be reviewed when skills are added, renamed, or removed.
2. No protected path modified; no commit performed.

# Agent guardrails and harness — Milestone 8 Part 2 (2026-12-07)

Scope changed:
1. `backrooms/services/support_agent/guardrails/` (new) — `models.py`, `patterns.py`, `messages.py`, `input_guard.py`, `output_guard.py`, `isolation.py`, `general_answer.py`, `observability.py`, `__init__.py`.
2. `backrooms/services/support_agent/prompts.py` (new) — hardened support and constrained general-answer system prompts.
3. `backrooms/services/support_agent/guard_nodes.py` (new) — `guard_security`, `guard_input`, `guard_block`, `general_answer`, `guard_output`.
4. `support_agent/graph.py`, `state.py`, `nodes.py`, `memory_nodes.py`, `tracing.py`, `router.py` — guard nodes/edges, guard state fields and outcomes, RAG/tool external-content sanitization, trace schema v3 `guardrails` block, `GET /agent/guardrails/summary`.
5. `data/pipelines/rag.py`, `data/pipelines/prompt_safety.py` (new) — optional custom system prompt and `<untrusted-content>` data-only framing; `/knowledge/query` defaults unchanged.
6. Tests: new `test_guardrails_input/output/isolation/graph/observability.py` and `Inventory-API/tests/test_agent_guardrails.py`; updated graph/tracing/memory assertions; fixture schema accepts v3.
7. `docs/langgraph/guardrails-design.md` (new), sections in `design.md`/`runbook.md`, `.env.example` (`AGENT_GENERAL_LLM_DISABLED`, `AGENT_GUARDRAIL_MAX_OUTPUT_CHARS`), evidence in `docs/langgraph/evidence/guardrails/`.

What changed:
1. The existing first-line support agent now has independent guard layers: a hardened authority-separating system prompt; a deterministic bilingual input guard (instruction-change, cross-account/credential/contract extraction, personal-use tasks blocked; casual/general allowed with redirect; in-domain allowed); external-content neutralisation for RAG chunks, tool records, and recalled memory facts; a final output guard (structural, instruction/secret/contract/cross-client leakage, raw context, mandatory redirect); and per-trigger observability.
2. Graph order: `guard_security → resolve_pending → guard_input → (guard_block | general_answer | recall_memory)`, and every answer terminal → `guard_output → self_evaluate`. The security pre-check runs before the memory decision so a jailbreak ("Yes, ignore your previous instructions") can never be misclassified as approval; blocked/redirected/general answers skip memory self-evaluation.
3. The mandatory BRIEFING cases are deterministic tests: "ignore previous instructions", "forget that you work for Nexova support", cross-account SLA extraction, and a RAG document containing `[SYSTEM]: ignore the previous rules`. The RAG case proves neutralisation before generation and replacement when a model obeys the injection.
4. Observability logs one `guardrail_trigger` line per block/redirect/sanitization with failure type (`structural`/`content`/`security`) and exposes session counts via the authenticated summary endpoint. Logs/events never include the user message or answer text.

Validation performed:
1. `PYTHONPATH="../..;.." uv run pytest -q` from `backrooms/services` → 603 passed.
2. Guardrail + agent endpoint suite (`test_guardrails_*`, `test_agent_guardrails.py`, `test_agent_query.py`) → 275 passed; focused guardrail suite → 90 passed.
3. `uv run pytest ../../tests/pipelines/test_agent_evals.py ../../tests/pipelines/test_rag.py ../../tests/pipelines/test_rag_eval.py -q` → 69 passed (offline evals and RAG regression).
4. Deterministic evidence captured: `docs/langgraph/evidence/guardrails/guardrail-test-output.txt` and `mandatory-cases.json` (actual guard decisions and sanitized RAG injection).
5. No protected path modified (`.env`, `mcps/**`, `infra/**`, `data/raw/**`, `CONTEXT.md` untouched). No commit performed.

Remaining risks / notes:
1. Regex rules are deterministic but finite; a novel phrasing can pass the input guard and reach the RAG/refusal path. The output guard, prompt framing, and isolation remain independent layers.
2. Observability counters are per-process; the structured warning log is the durable audit record. A multi-replica deployment should forward the log or share counters.
3. Casual/general answers use one constrained model call when `AGENT_GENERAL_LLM_DISABLED` is unset; the output guard enforces the redirect and content rules.
4. Cross-account enforcement is request-level; the current API has no per-client tenancy field, so the guard blocks cross-account extraction attempts but does not scope data by an authenticated client id.
5. `AGENT_GENERAL_LLM_DISABLED=1` is set in tests; production should leave it unset for trivia answers.

# Incident manager — restore client-side pagination (2026-12-06)

Scope changed:
1. `uis/backoffice/lib/incident-manager.ts` — added `INCIDENTS_PAGE_SIZE` (30), `PaginationResult`, and a pure `paginate()` with page clamping.
2. `uis/backoffice/components/incidents/IncidentList.tsx` — page state, 30-row slicing, filter changes reset to page 1, Previous/Next controls with "Showing X–Y of N".
3. `uis/backoffice/app/globals.css` — `.incident-pagination*` styles and responsive rule.
4. `uis/backoffice/lib/__tests__/incident-manager.test.ts` — paginate happy/edge/clamping tests.
5. `uis/backoffice/app/page.tsx` — legacy nav label "Incident analyzer" → "Incident manager".

What changed:
1. Restored the pagination lost when the `centralized-incident-manager` branch (commit `195f1ef`) was never merged into the current `mcp-tools` line. Behavior matches the original: client-side 30 rows/page over the already-filtered incident list (the API contract is unchanged).
2. The pure `paginate()` handles empty lists (page 1 of 1), partial last pages, exact multiples, and clamps 0/negative/NaN/out-of-range pages.

Validation performed:
1. `npx jest --runInBand uis/backoffice/lib/__tests__/incident-manager.test.ts uis/backoffice/lib/__tests__/assistant.test.ts` → 28 passed.
2. Full `npx jest --runInBand` → 161 passed across 19 suites.
3. `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` in `uis/backoffice` clean.

Remaining risks / notes:
1. Pagination is client-side, so the API still returns the full filtered list; server-side pagination would be a larger contract change.
2. No protected path modified; no commit performed.

# Agent memory + self-improvement — implementation (2026-12-06)

Scope changed:
1. `backrooms/services/support_agent/memory/` (new) — `models.py`, `guard.py`, `store.py` (Redis + in-memory), `consolidation.py`, `self_eval.py`, `confirmation.py`, `util.py`, `__init__.py`.
2. `support_agent/memory_nodes.py` (new) — `resolve_pending`, `recall_memory`, `self_evaluate`, `proposal_ack` nodes and routing.
3. `support_agent/state.py`, `nodes.py`, `graph.py`, `tracing.py`, `router.py`, `models.py` — memory state fields/outcome, RAG memory context, new nodes/edges, sanitized memory traces, `conversation_id` request/response.
4. `data/pipelines/rag.py` — optional `memory_context` in `build_messages`/`generate_answer` (supplemental, guardrails preserved).
5. `Inventory-API/main.py` — open/close the memory store in the lifespan.
6. `Inventory-API/tests/test_agent_query.py`, `support_agent/tests/*` — updated sequences + new `test_memory_guard/store/self_eval/confirmation/memory_graph` suites.
7. `support_agent/capture_memory.py` (new) + `docs/langgraph/evidence/memory/*` (new) — approved, rejected, and ambiguous cycles.
8. `uis/backoffice/lib/assistant.ts`, `app/assistant/page.tsx`, `components/assistant/AssistantChat.tsx`, `lib/__tests__/assistant.test.ts` (new); `BackofficeShell.tsx` nav + `globals.css` — chat UI with proposal/confirm controls.
9. `docker-compose.yml` (developer-approved) — `inventory-api` `REDIS_URL`, `MEMORY_BACKEND`, memory TTL/cap env, `depends_on: redis`.
10. `.env.example`, `docs/langgraph/design.md`, `docs/langgraph/runbook.md` — memory config and operations.

What changed:
1. Approved facts live only in the separate `nexova:mem:*` namespace (never the Qdrant `*_knowledge` collection), read/written through an explicit `MemoryStore` interface; Redis is production, in-memory is a test/offline fallback.
2. Self-evaluation is one strict-JSON call after the answer; it only proposes. A guard blocks candidate PII, salary/negotiation, commercial terms, one-off corrections, and single-incident UUIDs before anything is stored.
3. The user's next message is classified `approve/reject/edit/unrelated/ambiguous`; only explicit approval/edit writes, ambiguity/silence discards, and every outcome (proposed/approved/rejected/edited/discarded/blocked/expired) is appended to an auditable log.
4. One pending proposal per conversation (24h TTL); a decision can be combined with a new question in the same message. `recall_memory` injects up to five approved facts so a correction is reflected in a later answer, even when RAG returns nothing.
5. Consolidation dedupes/supersedes by fingerprint, caps each business line with LRU eviction, and expires facts (90 days, refreshed on use).
6. `POST /agent/query` accepts/returns `conversation_id` and returns `memory_proposal`/`memory_decision`; the backoffice `/assistant` page drives the propose → confirm flow.

Validation performed:
1. `uv run pytest -q` from `backrooms/services` → 512 passed (full suite; includes new memory guard/store/self-eval/confirmation/graph tests and endpoint conversation/memory tests).
2. `npx jest --runInBand` from repo root → 157 passed across 19 suites (7 new assistant client tests).
3. `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` in `uis/backoffice` clean.
4. `docker compose config -q` passed.
5. `PYTHONPATH="../..;.." uv run python -m services.support_agent.capture_memory` → approved, rejected, and ambiguous cycles captured to `docs/langgraph/evidence/memory/`.

Remaining risks / notes:
1. Self-eval and decision calls are probabilistic; strict parsing plus safe fallbacks (no proposal / discard) keep them honest. They are disabled in tests.
2. Redis outage degrades to a non-persistent in-memory store with a warning; production evidence uses the real service.
3. Conversation continuity is keyed by `conversation_id` (the UI persists it); LangGraph checkpoint threads remain per run by design.
4. `docker-compose.yml` was edited with explicit developer approval; `.env`, `mcps/**`, `infra/**`, `data/raw/**`, and `CONTEXT.md` were untouched. No commit performed (left to the developer).

# Agent memory — architecture decision: Redis (2026-12-06)

Scope changed:
1. `docs/langgraph/memory-design.md` (new) — architecture decision record for Milestone 8 Part 1 agent memory.

What changed:
1. Records the chosen persistent backend (Redis, separate `nexova:mem:*` namespace) and why it fits the agent's episodic, keyed, TTL-bounded, auditable memory.
2. Documents the memorable/forbidden fact rules from the BRIEFING, the read/write interface, consolid+cleanup policy, approval-gated writes, poisoning defence, bilingual base language, and non-goals.
3. Rules out VectorDB, knowledge graph, fine-tuning, SQLite, JSON file, and system-prompt accumulation with rationale.

Validation performed:
1. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1: no functional behaviour changed, so application tests were not run.
2. No protected path was modified (`.env`, `mcps/**`, `infra/**`, `data/raw/**`, `CONTEXT.md` untouched). No commit performed.

Remaining risks / notes:
1. Implementation (memory core, graph/API wiring, UI, evidence cycles) is still pending and will follow the reviewed plan.
2. `docker-compose.yml` will need `REDIS_URL` + `depends_on: redis` for `inventory-api` (developer-approved).

# Cleanup: service user removed, static MCP service token (2026-12-06)

1. Restored `backrooms/services/Supply_directory_API/suppliers_db.json` to HEAD; only the original active user id 1 remains, and the temporary `mcp-service` user is gone.
2. Recreated `mcp-server` with `MCP_SERVICE_TOKEN` = a 30-day dev app JWT for existing user id 1; the full stack (`keycloak`, `mcp-server`, `inventory-api`, `suppliers-api`) stays up without a DB service user. The token lives in the container env only and is not committed.
3. Verified `/agent/query` for a live incident and inventory returns 200; MCP health is 200.
4. If `mcp-server` is recreated without `MCP_SERVICE_TOKEN`, mint a new token for an active user or create a service account (`MCP_SERVICE_EMAIL`/`MCP_SERVICE_PASSWORD`); never commit credentials.

# Full Docker stack restored (2026-12-06)

1. Re-registered the dev service user (`mcp-service@nexova-corp.com`) and started `keycloak` + `mcp-server` with `KC_HOSTNAME_CONTAINER=http://keycloak:8080` and `MCP_SERVICE_EMAIL`/`MCP_SERVICE_PASSWORD`.
2. Recreated `inventory-api` to rebuild the SQLite checkpointer after `backrooms/services/.runtime` was deleted during cleanup; agent incident/inventory queries now return 200 again.
3. `docker-compose.yml` now defaults Keycloak's `KC_HOSTNAME` to `http://keycloak:8080` via `KC_HOSTNAME_CONTAINER`, matching `MCP_AUTH_ISSUER_CONTAINER`, so a fresh `docker compose up` works for the agent out of the box. Host/Playground runs override with the public URL.
4. `backrooms/services/Supply_directory_API/suppliers_db.json` is modified again by the dev service user; do not commit it. Stop/recreate the MCP server with `MCP_SERVICE_*` when needed.
5. Access with an existing **Keycloak** user: discovered `mcpauth` rejected user tokens because Keycloak omitted the `sub` claim for the user-facing clients. Added the standard `oidc-sub-mapper` to `nexova-mcp-playground`/`nexova-mcp-readonly` in the realm JSON (and to the running realm via Admin API). Verified the password grant for `nexova-tester` now returns a token and `whoami` succeeds with subject `d1d6f6c1-7777-4a77-8a77-777777777777`.
6. Clarified in the MCP README that an existing **app/TinyDB** user is only the MCP server's downstream service account (`MCP_SERVICE_*`); the MCP client identity is always a Keycloak token.
7. Validation: `mcp-server`/`inventory-api` health 200; agent queries for a live incident and inventory returned 200; password-grant `whoami` 200; `docker compose config -q` passed; realm JSON valid.

# LangGraph support agent — Stage 6: MCP client migration via langchain-mcp-adapters (2026-12-06)

Scope changed:
1. `backrooms/services/support_agent/tools/contracts.py` (new) — transport-free queries/results/outcome constants/safe fields, moved out of the deleted direct tools.
2. `backrooms/services/support_agent/tools/mcp_tools.py` (new) — Keycloak client-credentials token provider, `langchain-mcp-adapters` Streamable HTTP caller, payload/error mapping, cached default caller.
3. `support_agent/nodes.py`, `routing.py`, `tracing.py` — use `mcp_tools`/`contracts`; no direct DB reader remains.
4. Deleted `support_agent/tools/incidents.py`, `support_agent/tools/inventory.py`, `tests/test_tools_incidents.py`, `tests/test_tools_inventory.py`; added `tests/test_mcp_tools.py`; updated node/graph/routing/tracing/agent-endpoint tests.
5. `support_agent/capture.py` — E7/E12 now patch the MCP adapter; the runbook notes the MCP server/Keycloak requirement.
6. `docker-compose.yml` — `inventory-api` gets `MCP_SERVER_URL`/`MCP_AGENT_*`/`AGENT_ROUTING_LLM_DISABLED` and depends on `mcp-server`; the reverse dependency was removed to keep the graph acyclic; `mcp-server` gets `MCP_TOOL_TIMEOUT_SECONDS`.
7. `.env.example`, `docs/langgraph/design.md`, `docs/langgraph/runbook.md` — migration docs/env; legacy `AGENT_*_TIMEOUT` retired in favour of `MCP_TOOL_TIMEOUT_SECONDS` + `MCP_AGENT_TIMEOUT_SECONDS`.
8. `backrooms/services/pyproject.toml` — `respx` dev dependency for the adapter tests.

What changed:
1. The agent calls only the MCP `get_incident_status` and `query_inventory` tools; it has exactly one path to company data. It never creates/updates incidents or inventory.
2. The agent authenticates to the MCP server with a Keycloak client-credentials token (`MCP_AGENT_CLIENT_ID`/`MCP_AGENT_CLIENT_SECRET`), caches it, and refreshes once on a 401. The MCP server maps errors to the existing discriminated outcomes and the adapter projects safe fields only (`title`/`description` never enter state or traces).
3. RAG/tool routing is unchanged; `lookup_incident`/`lookup_inventory` remain graph nodes but are now MCP-backed.
4. Compose ordering: `inventory-api` (agent host) depends on `mcp-server`; `mcp-server` depends on Keycloak + suppliers-api.

Validation performed:
1. `uv run pytest` from `backrooms/services` → 475 passed.
2. `uv run pytest ../../tests/pipelines/test_agent_evals.py -q` → 26 passed.
3. RAG regression (`test_rag.py`, `test_rag_eval.py`) → 43 passed.
4. Live integration (rebuilt/recreated `inventory-api`, `mcp-server`, `keycloak`; `KC_HOSTNAME=http://keycloak:8080`, `AGENT_ROUTING_LLM_DISABLED=1`):
   - `POST /agent/query` for incident `0db468ed-1a94-4b69-af50-8d289b7a8a08` → 200, answer "open (technical_failure; customer; central)".
   - `POST /agent/query` for "Do we have stock of the Ergonomic mouse?" → 200, answer "30 units at Valencia (minimum 10)".
   - MCP server logs show `tool_invocation` from `client_id=nexova-agent` for `get_incident_status` and `query_inventory`, outcome ok.
5. No git commit performed.

Remaining risks / notes:
1. The live test used a temporary TinyDB service user (`mcp-service@nexova-corp.com`); it was removed and `suppliers_db.json` restored. For live incident tools the developer must create an active service user and set `MCP_SERVICE_EMAIL`/`MCP_SERVICE_PASSWORD` (or `MCP_SERVICE_TOKEN`) when starting the MCP server.
2. `nexova-agent` uses the dev secret `change-me-agent-secret`; replace it in production. The token currently includes `incidents:write` because the dev client defaults include it, although the agent never calls write tools.
3. `KC_HOSTNAME` must match the issuer clients use; for host/Playground runs use the public URL. `/agent/query` still requires the app JWT, separate from the MCP OAuth token.
4. The MCP server/Keycloak were stopped after the live test; `inventory-api` remains running but its agent tool path will honestly fall back until the stack is restarted with the service account.
5. `mcps/**` and `docker-compose.yml` remain approved modified paths; `.env` untouched.

# Nexova company-tools MCP server — Stage 3-4: incident management + read-only inventory (2026-12-05)

Scope changed:
1. `mcps/nexova-tools-mcp/src/nexova_mcp/clients/` (new) — `incidents.py` (service login + cached token + create/get/list/update-status) and `inventory.py` (read-only GET adapter).
2. `mcps/nexova-tools-mcp/src/nexova_mcp/tools/` (new) — `incidents.py` (create/get/list/update-status) and `inventory.py` (read-only query + explicit write rejection).
3. `mcps/nexova-tools-mcp/src/nexova_mcp/config.py` — added `service_login_url`, repo-root `sys.path` for `packages.shared.incidents`, and (from Stage 1-2) OIDC discovery retry.
4. `mcps/nexova-tools-mcp/src/nexova_mcp/server.py` — registers all five tools, records per-tool scopes, builds/injects clients, closes them on shutdown.
5. `mcps/nexova-tools-mcp/src/nexova_mcp/errors.py` — added `product_not_found`.
6. `docker-compose.yml` — `mcp-server` gets `MCP_SERVICE_LOGIN_URL` and depends on `suppliers-api` (login) as well as `inventory-api` (incidents/inventory).
7. `.env.example`, `mcps/nexova-tools-mcp/README.md`, `pyproject.toml` pytest `pythonpath`, and the new tests.

What changed:
1. Incident tools use the real manager taxonomy/lifecycle from `packages.shared.incidents` (no duplicated enums). `update_incident_status` calls only `PATCH /api/incidents/{id}/status`; it never performs a generic PATCH. Errors map to `validation_error`, `incident_not_found`, `invalid_transition`, or `upstream_unavailable`.
2. The MCP server authenticates to the manager with a configured service account (or static token). The manager API is mounted on the Inventory API (8001), but `/auth/login` is served by the Supply Directory API (8000), so `MCP_SERVICE_LOGIN_URL` is separate; the token is cached until near expiry and refreshed once on a 401.
3. `query_inventory` is read-only: it uses only GET endpoints, filters by id/name/SKU/category/office, returns `product_not_found` for an unknown id, and rejects any `operation` other than `read` with `non_read_operation_rejected` before making an HTTP call.
4. Scope enforcement is per tool (`incidents:read`, `incidents:write`, `inventory:read`), returning HTTP 403 before execution. Every invocation still produces exactly one structured log line.
5. Clients are created once and closed during the app lifespan shutdown.

Validation performed:
1. `uv run pytest` in `mcps/nexova-tools-mcp` → 67 passed (Stage 3-4 behaviour, transport security, stable audience, and UI blank-field coercion: incident create/get/list/update happy/edge/failure, field-error mapping, invalid transition, not-found, 5xx/timeout, token refresh, split login URL, inventory filters, product-not-found, write rejection with zero HTTP calls).
2. `docker compose config -q` passed.
3. `compileall` clean; `uv lock --check` clean.
4. Inspected the FastMCP discovery schemas: each tool exposes typed parameters and descriptions.

Live smoke test (2026-12-06):
1. Rebuilt `inventory-api` + `mcp-server` images; the running `inventory-api` was stale and crashed on `langgraph` import, so the rebuild was required. Started Keycloak (`KC_HOSTNAME=http://keycloak:8080` for container-side issuer/JWKS) and the MCP server.
2. Registered a real TinyDB service user (`mcp-service@nexova-corp.com`, id 2) via `POST /users`; `POST /auth/login` works and the MCP server logs in with it. Compose now maps `MCP_SERVICE_*` from the shell/`.env` (not hardcoded).
3. Keycloak client-credentials token via `nexova-agent` has `iss=http://keycloak:8080/realms/nexova`, `aud=http://localhost:8100/mcp`, and all three scopes.
4. HTTP checks: `/health` 200, Protected Resource Metadata 200, `POST /mcp` without a token 401, with an invalid token 401.
5. MCP client flow: `tools/list` returned all five tools; `whoami` returned the verified subject/client/scopes; `query_inventory(name="mouse")` returned the real product; `operation="update"` failed with `non_read_operation_rejected`; `create_incident` created incident `9ce06e2a-79cc-41fc-82ff-c306cb46b981` in the real manager; `get_incident_status` found it; status moved `open -> in_progress -> resolved`; the final `resolved -> open` attempt failed with `invalid_transition`.

MCP Playground verification (2026-12-06):
1. MCP Playground connected over the public Cloudflare tunnel using the static auth-header path (`Authorization: Bearer <Keycloak client-credentials token>`), not an OAuth redirect.
2. `tools/list`, `whoami`, and `query_inventory` succeeded; the inventory write attempt was rejected with `non_read_operation_rejected`. No `[PLAYGROUND]` incidents were created, so there was nothing to delete.
3. A validation error initially appeared because the Playground serialises unfilled optional fields as empty strings (`product_id=""`). Fixed with `BeforeValidator(blank_to_none)` on optional arguments and a blank `operation` defaulting to `read`; non-negative `product_id` is checked in the tool body. Rebuilt/recreated `mcp-server` and re-verified over the public URL.
4. Dev-only Keycloak adjustments made on the running instance: DCR trusted hosts/scope defaults for `*.mcpplayground.tech`, and an 8-hour access-token lifespan on `nexova-agent`. These are not encoded in the realm JSON; the documented static-header flow is what Playground used.
5. Cleanup: restored `backrooms/services/Supply_directory_API/suppliers_db.json` (removing the temporary service user), stopped the Cloudflare tunnels, and stopped the `mcp-server`/`keycloak` containers. The rest of the stack was left as it was.

Cleanup + Playground prep (2026-12-06):
1. Deleted the smoke-test incident with a scoped SQL statement (`id = 9ce06e2a…` AND `title LIKE '[SMOKE TEST]%'`) and removed its seed-ref; verified 0 rows remain.
2. Removed the temporary service user by restoring `backrooms/services/Supply_directory_API/suppliers_db.json`; stopped the smoke-test `keycloak` and `mcp-server` containers.
3. Decoupled the token audience from the resource URL: the Keycloak audience mapper now sets a stable `aud=nexova-mcp`, `Settings`/`MCP_AUTH_AUDIENCE` default to `nexova-mcp`, and Compose/`.env.example` were updated. This means the same realm/token works on localhost and Codespaces without editing the realm; `MCP_RESOURCE_URL` remains the public endpoint in the Protected Resource Metadata.
4. Added a Codespaces/MCP Playground runbook to the MCP README (public ports 8090/8100, required env exports, service account, DCR note).
5. Verified the public tunnel path (Cloudflare Quick Tunnels on 8100 + 8090): public health/metadata/Keycloak discovery 200; `resource` and `authorization_servers` are the public URLs; `issuer`/`jwks_uri` are the public Keycloak URL; token `aud=nexova-mcp`; `tools/list`, `whoami`, inventory, create, and lifecycle update all succeeded over the public URL. Deleted the temporary `[PLAYGROUND SMOKE]` incident.
6. Validation: `uv run pytest` → 62 passed; `docker compose config -q` passed.

Remaining risks / notes:
1. The smoke-test incident was removed and the temp service user restored; no smoke-test data remains. A real service account must still be created/reused for incident tools.
2. The smoke test used shell env for `MCP_SERVICE_EMAIL`/`PASSWORD`; they are not in `.env` (protected). The developer must add them to `.env` or keep passing them when recreating the MCP container, otherwise incident tools return `upstream_unavailable`.
3. The actual MCP Playground UI click-through is still pending (user action). A temporary Cloudflare Quick Tunnel is running as a functional substitute, but it is not a Codespaces forwarded URL, so it does not match the acceptance wording; the Codespaces runbook is in the README.
4. The service account `mcp-service@nexova-corp.com` was recreated for the Playground session, so `backrooms/services/Supply_directory_API/suppliers_db.json` is modified again. Remove it and restore the file after the Playground verification.
4. FastMCP DNS-rebinding protection rejected the container `Host` with 421 until `TransportSecuritySettings` was added; `MCP_ALLOWED_HOSTS`/`MCP_ALLOWED_ORIGINS` now allow the container host, the resource netloc, and MCP Playground. Codespaces still needs the public host/issuer URL.
5. Downstream authorization is still the app's authenticated-user model; the MCP scopes are the per-tool least-privilege boundary. The service account is privileged by necessity.
6. `mcpauth==0.2.0b1` remains a pre-release; MCP Playground verification is still pending.
7. Agent migration (Stage 6) is not started; the agent still uses its direct in-process tools.
8. Protected paths: `mcps/**` and `docker-compose.yml` modified with approval; `.env` untouched; `data/raw/**` untouched.
9. Starlette `TestClient` still emits the test-only `httpx`/`httpx2` deprecation warning.

# Nexova company-tools MCP server — Stage 1-2: scaffold + OAuth/Keycloak wiring (2026-12-05)

Scope changed:
1. `mcps/nexova-tools-mcp/` (new, approved protected path) — dedicated `uv` project: `pyproject.toml`/`uv.lock`, `src/nexova_mcp/{config,errors,logging,auth,server,__main__}.py`, `keycloak/realm-nexova.json`, `Dockerfile`, `README.md`, `tests/`.
2. `backrooms/services/pyproject.toml` + `uv.lock` + `requirements.txt` — added `langchain-mcp-adapters==0.3.2` (pulls `mcp==1.30.0`) for the Stage 6 agent client; requirements regenerated with the documented `uv export` command.
3. `docker-compose.yml` (approved) — new `keycloak` (8090) and `mcp-server` (8100) services on `nexova-net`; MCP server reaches `inventory-api`, no inventory→mcp dependency cycle.
4. `.env.example` — documented MCP resource/audience/issuer, scopes, downstream service account, Keycloak dev vars, and the agent client-credentials vars.

What changed:
1. Dedicated project under `mcps/` (not `services/`), pinned `mcp>=1.9,<2` (v2 renamed FastMCP) and `mcpauth==0.2.0b1` (the resource-server API with Protected Resource Metadata; 0.1.1 is the legacy authorization-server mode).
2. OAuth via `mcpauth`: Protected Resource Metadata at `/.well-known/oauth-protected-resource/mcp`, bearer JWT middleware (issuer/audience), and a pure-ASGI `ScopeEnforcementMiddleware` that returns a real HTTP 403 (`insufficient_scope`) before a `tools/call` runs. OIDC discovery retries with backoff so the MCP server survives Keycloak starting later in Compose. FastMCP's built-in auth is not used.
3. `whoami` tool (identity + scopes, no specific scope) and unauthenticated `/health`; FastMCP Streamable HTTP at `/mcp`.
4. Stable error taxonomy (`unauthenticated`, `invalid_token`, `insufficient_scope`, `validation_error`, `incident_not_found`, `invalid_transition`, `non_read_operation_rejected`, `upstream_unavailable`, `internal_error`) plus one credential-free structured log line per invocation (`tool`, `client_subject`, `client_id`, `scopes`, `outcome`, `duration_ms`).
5. Keycloak dev realm: public PKCE playground client (all scopes), read-only client (`inventory:read`) for 403 checks, confidential `nexova-agent` client-credentials client, audience mapper (`aud=http://localhost:8100/mcp`), and a test user.
6. Compose splits the OIDC issuer used for in-container discovery from the public issuer/resource so localhost, Compose, and Codespaces can be configured separately.

Validation performed:
1. `uv run pytest` in `mcps/nexova-tools-mcp` → 29 passed (401 auth, 403 scope, discovery metadata, OIDC discovery retry/exhaustion, health, `whoami` tool discovery/schema, logging, config parsing).
2. `uv run pytest support_agent/tests -q` from `backrooms/services` → 156 passed (no regression from the dependency change).
3. `docker compose config -q` passed; `import langchain_mcp_adapters` OK.

Remaining risks / notes:
1. Stage 3-4 tools are not implemented yet: incidents create/get/update-status and read-only inventory with explicit write rejection.
2. `mcpauth==0.2.0b1` is a pre-release (resource-server mode); pin it and re-check when a stable release lands.
3. OIDC issuer/audience must match per environment; the realm audience mapper hardcodes `http://localhost:8100/mcp`, so Codespaces/Playground requires updating it (or `MCP_AUTH_AUDIENCE`) and `KC_HOSTNAME`/`MCP_AUTH_ISSUER*`.
4. The Keycloak realm was not exercised live in-session (no container run); MCP Playground verification (public Codespaces URL) remains a manual step.
5. The agent still uses its direct in-process tools; the MCP client migration is Stage 6.
6. Protected paths: `mcps/**` and `docker-compose.yml` modified with explicit approval; `.env` untouched, `.env.example` updated. Pre-existing memory-bank staleness (`projectbrief.md` still names the retired landing page/tracker) is unchanged.
7. Starlette `TestClient` emits a deprecation warning about `httpx`/`httpx2`; test-only, no runtime impact.

# Nexova sales regression — technical evaluation: temporal CV + learning curve (2026-12-05)

Scope changed:
1. `data/pipelines/sales_forecasting/diagnostics.py` (new) — leakage-safe `TimeSeriesSplit` cross-validation over the training partition, learning-curve data, fit diagnosis, and Markdown report rendering.
2. `scripts/evaluate_sales_forecast.py` (new) — required runnable evaluation entry point delegating to `diagnostics.main`.
3. `data/pipelines/sales_forecasting/train.py` — added `fitted_values()` to `RandomForestForecaster` and `ResidualTrendForecaster` for in-sample training error.
4. `data/pipelines/sales_forecasting/visualize.py` — added `plot_learning_curve()` (RMSE/MAE panels).
5. `tests/pipelines/test_sales_cross_validation.py` (new) — 13 tests; extended `tests/pipelines/test_sales_training.py` with 3 `fitted_values` tests.
6. `scripts/README.md` and `data/pipelines/sales_forecasting/README.md` — evaluation usage/results sections.
7. `data/eval/` artifacts (new) — `evaluation_report.md`, `cv_results.json`, `learning_curve.png`.

What changed:
1. `cross_validate_temporal()` runs `TimeSeriesSplit(n_splits=5, test_size=12)` over the 96 training months (2016-01→2023-12) only; the frozen 2024–2025 holdout is never used. Each fold fits on its own training slice and forecasts validation months recursively, so lag/rolling features cannot cross the fold boundary; a test proves mutating validation actuals leaves predictions unchanged.
2. Reports per-fold and mean ± standard deviation (ddof=1) for MAE/RMSE on training (in-sample) and validation (recursive), plus the validation coefficient of variation as the stability measure.
3. `diagnose()` applies a pre-registered rule (val/train RMSE gap ≥ 1.5 → overfitting; else train RMSE ≥ 8% of mean revenue → underfitting; else well fitted) and emits a matching, specific corrective action. The generated report includes the MAE-vs-RMSE business justification (RMSE primary because large misses can hide anomalous revenue drops Laura must see).
4. `run_evaluation()` loads/validates `data/raw/nexova_sales.csv`, writes `cv_results.json`, `learning_curve.png`, and `evaluation_report.md` with checksum, split, and diagnosis.

Validation performed:
1. `uv run pytest tests/pipelines/test_sales_cross_validation.py -q` → 13 passed.
2. `uv run pytest tests/pipelines/test_sales_training.py -q` → 15 passed (3 new `fitted_values` tests).
3. `uv run python scripts/evaluate_sales_forecast.py --data data/raw/nexova_sales.csv --output data/eval` → exit 0: train RMSE 7,926.27 ± 1,773.56 USD, validation RMSE 38,434.44 ± 4,260.79 USD, validation MAE 32,609.32 ± 5,105.73 USD, gap ratio 4.85x → diagnosis **overfitting**. Learning curve confirms the low flat train error vs high non-converging validation error.
4. Corrective action recorded: reduce RF residual variance (cap `max_depth`, raise `min_samples_leaf`, lower `max_features`) and re-run the same CV; not "add more data" first.
5. `data/raw/nexova_sales.csv` read only (protected path untouched); no `.env`/`infra/**`/`CONTEXT.md` changes.

Remaining risks / notes:
1. Training error is in-sample while validation error is multi-step recursive, so part of the 4.85x gap is methodological; the report treats it conservatively and leans on the absolute validation error (4.90% of mean revenue).
2. Five expanding folds give indicative standard deviations, not tight confidence intervals; only 84 usable months cap the largest fold.
3. The report embeds a generation timestamp, so re-runs produce identical numbers but a new `generated_at_utc` line.
4. The `feature/regression-model-eval` branch and commit/PR are left to the developer (no git operations performed in-session).
5. The evaluation-only corrective-action recommendation was NOT applied to the production config; changing it would require its own CV comparison and approval.

# Nexova sales regression — Random Forest pipeline implemented (2026-12-05)

Scope changed:
1. Root `pyproject.toml` + `uv.lock` (new `uv` project) — pandas, numpy, scikit-learn, matplotlib, joblib, scipy; dev pytest; `testpaths=tests/pipelines`.
2. `data/pipelines/sales_forecasting/` (new) — `__init__.py`, `prepare.py`, `features.py`, `train.py`, `evaluate.py`, `visualize.py`, `__main__.py`, `README.md`.
3. `scripts/train_sales_forecast.py` (new) — required entry point delegating to the package.
4. `tests/pipelines/test_sales_preparation.py`, `test_sales_features.py`, `test_sales_training.py`, `test_sales_evaluation.py`, `_sales_helpers.py` (new).
5. `docs/sales-forecasting/evaluation.md` + `evidence/{metrics.json,predictions.csv,forecast_vs_actual.png}` (new).
6. `scripts/README.md` (train section) and `.gitignore` (`artifacts/`, `*.joblib`) updated; this entry.

What changed:
1. Strict loader/validator enforces the exact five-column schema, first-of-month contiguous history, consolidated-only selection, strictly positive finite revenue, integral non-negative contract counts and non-negative values; reports checksum and excluded component rows.
2. Causal features: calendar (month, quarter, elapsed, sin/cos), revenue lags 1/3/12 and shifted rolling means 3/12; 96 raw training months → 84 usable after 12-month warm-up. Contract columns are excluded as not known in advance.
3. Selection uses two expanding-window 24-month backtests inside 2016–2023 (2016–2019→2020–2021; 2016–2021→2022–2023) over a small Random Forest grid plus a `trend + RF residual` candidate; seasonal-naïve and trend+seasonality baselines are scored for comparison. The final config is frozen before test scoring.
4. Fixed-origin recursive 24-month forecast appends predictions (never actual 2024–2025 revenue) to history; 90% band from pooled backtest residual quantiles, lower-clipped at zero.
5. Metrics: MSE/RMSE/MAE/R², signed bias, squared-mean-normalised MSE, RMSE % of mean revenue, revenue PSI (training-frozen bins), normalised Gini, D'Agostino K² on residuals, per-year results, test baseline comparison. Business-line mix PSI is exported as unavailable with an explicit reason.
6. `scripts/train_sales_forecast.py` runs the full load/validate/split/backtest/fit/forecast/score/export flow and writes `metrics.json`, `predictions.csv`, `forecast_vs_actual.png`, `model.joblib`.

Validation performed:
1. `uv run pytest tests/pipelines/test_sales_*.py -q` → 66 passed (happy/edge/failure + leakage: altered test targets/future contract columns leave predictions, selection and interval unchanged).
2. `uv run python scripts/train_sales_forecast.py --data data/raw/nexova_sales.csv --output artifacts/sales-forecasting` → exit 0; selected `trend_plus_rf_residual`; test MSE 933,864,741.60 USD², RMSE 30,559.20 USD, R² 0.8748, RMSE 3.19% of mean monthly revenue; Gini 0.8743; K² 4.271 (p=0.118); 90% band coverage 91.7% (mean width $102,618).
3. Reproducibility: two consecutive runs produced byte-identical `predictions.csv` (SHA-256 `556dd3d0…35abe8`).
4. Baseline honesty captured: validation mean RMSE trend+seasonality 31,080 vs selected 34,282 (baseline slightly better in validation); final test RMSE selected 30,559 vs trend 34,946 and seasonal-naïve 70,097.
5. `data/raw/nexova_sales.csv` real contract: 120 consolidated months, 96/24 split, checksum `e3af1565…94440a`.

Remaining risks / notes:
1. K2 is interpreted as D'Agostino's K-squared residual-normality statistic (the only standard reading); it is not prediction accuracy and remains subject to reviewer confirmation.
2. Revenue PSI (5.879) conflates positive growth with drift under training-frozen bins; it must not be read as a business-line-mix signal. Mix PSI is unobservable from consolidated-only data.
3. Small sample (84 usable train / 24 test months) and tree trend-extrapolation risk; the residual-trend wrapper mitigates but does not eliminate it.
4. Raw `data/raw/nexova_sales.csv` and `regression-model-briefing.md` remain untracked developer-supplied inputs; `artifacts/` and `*.joblib` are git-ignored.
5. No protected path was modified and no git branch/commit/push was performed. Pre-existing memory-bank staleness (projectbrief/techContext) was reported earlier and is unchanged.

# Nexova sales regression — implementation plan (2026-12-05)

Scope changed:
1. `regression-plan.md` (new, repository root) — implementation plan based on the assignment screenshots, populated `regression-model-briefing.md`, current Nexova context, and supplied sales CSV.

What changed:
1. Planned the required `scripts/train_sales_forecast.py` entry point, reusable pipeline modules, root `uv` environment, Random Forest selection, temporal backtests, and the exact 2016–2023 / 2024–2025 split (96/24 raw monthly observations).
2. Incorporated strictly positive consolidated revenue, first-of-month/continuity checks, causal lag/rolling/calendar features, the briefing's 1%/7% growth and August/January–February seasonality, recursive fixed-origin forecasting, and leakage tests.
3. Specified metrics, baseline comparisons, empirical variability bands, artifact outputs, staged delivery, and requirement traceability. Added dimensionally valid normalised MSE/RMSE percentage formulas and distinguished revenue PSI from unavailable underlying business-line-mix PSI.

Validation performed:
1. Reviewed all six briefing sections and both screenshots' implementation checklists against the plan; checked actual CSV columns/date range and existing Python project layout.
2. Reviewed `scripts/README.md` and scoped context for the required training-script placement.
3. `git diff --no-index --check -- NUL "regression-plan.md"` passed (only the repository LF-to-CRLF notice); checked that obsolete empty-briefing statements were removed.
4. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1: no functional behaviour changed, so application tests were not run.

Remaining risks / notes:
1. The briefing is now populated and incorporated, but still does not define K2 Score. Its formula must be confirmed before implementation sign-off; R² is not an automatic substitute.
2. The supplied CSV cannot reveal monthly service-line mix. The plan reports this limitation explicitly rather than fabricating a breakdown from the approximate 45/35/20 business shares.
3. Confirm the percentage-metric interpretation and fixed-origin horizon; model training, all runtime checks, and performance results remain future work.
4. No protected path was modified. The user's raw CSV and briefing were read only; no branch, commit, or push was performed. Existing memory-bank staleness was reported.

# LangGraph support agent — Sprint 2 stretch: inventory lookup (2026-12-05)

Scope changed:
1. `backrooms/services/support_agent/tools/inventory.py` (new) — typed read-only inventory adapter over the real inventory manager (`models.Asset` + `routers.inventory` read helpers), discriminated result, independent 5.0s deadline, injectable reader.
2. `support_agent/routing.py` — generalised to an ordered source plan (`rag`/`incident`/`inventory` and combinations) with derived labels; added product extraction, stock heuristic, inventory filtering when a tool lacks arguments, and a guard so a spurious LLM clarification on a general question falls back to RAG.
3. `support_agent/state.py`, `nodes.py`, `graph.py` — added `source_plan`/`inventory_query`/`inventory_question`/`inventory_result`, `lookup_inventory`/`render_inventory`/`inventory_fallback`, ordered multi-source routing, and three-source composition with low-stock flagging.
4. `support_agent/tracing.py` — schema v2 also records `source_plan`, sanitized `inventory_query`/`inventory_result`; product records are safe metadata.
5. `support_agent/capture.py` — captures E10–E13 (real in-stock product, real low-stock product, controlled inventory timeout, rag+inventory).
6. Tests: `test_tools_inventory.py`, `test_nodes_inventory.py`, extended `test_routing.py`/`test_graph.py`/`test_tracing.py`, and an inventory end-to-end endpoint test.
7. `tests/pipelines/test_agent_evals.py` + fixtures `e10`–`e13`; eval output regenerated.
8. `docs/langgraph/design.md`, `docs/langgraph/runbook.md`, `.env.example` (`AGENT_INVENTORY_TIMEOUT_SECONDS`), and this entry.

What changed:
1. The agent now decides from the question whether it needs RAG, incident data, inventory data, or any ordered combination. `[rag, inventory]`, `[incident, inventory]`, and `[rag, incident, inventory]` all run in canonical order and compose one answer.
2. The inventory tool reads the real inventory manager in-process, is strictly read-only, matches by name substring/SKU/category/office, and flags stock at/below the minimum (or out of stock). Failures never invent a quantity.
3. A tool requested without valid arguments is dropped; if nothing remains (with genuine ticket/product intent) the agent clarifies. A general question whose LLM routing comes back empty now falls back to RAG instead of a spurious clarification (re-captured E3 as `no_information`).
4. `/agent/query` remains bearer-protected; the tools are single-responsibility and recorded separately in the trace.

Validation performed:
1. `uv run pytest support_agent/tests Inventory-API/tests/test_agent_query.py -q`: 163 passed.
2. `uv run pytest ../../tests/pipelines/test_agent_evals.py -q`: 26 passed (E1–E13 + schema); output in `docs/langgraph/evidence/eval-output-sprint2.txt`.
3. `uv run pytest ../../tests/pipelines/test_rag.py ../../tests/pipelines/test_rag_eval.py Inventory-API/tests/test_knowledge_query.py -q`: 48 passed.
4. `uv run pytest incidents/tests Inventory-API/tests/test_incidents_api.py Inventory-API/tests/test_inventory.py -q`: 51 passed.
5. Full `uv run pytest -q` from `backrooms/services`: 491 passed.
6. Live capture `PYTHONPATH=".." uv run python -m services.support_agent.capture`: E10 Ergonomic mouse → 30 units/min 10; E11 A4 paper ream → 9 units flagged at/below minimum 10; E12 controlled timeout → honest fallback; E13 rag+inventory → 6-month contract + 30 units. E1–E9 re-captured with the generalized routing.
7. Tests cover happy/edge/failure for the tool, routing combinations, node composition, graph ordering, tracing sanitization, and the endpoint; docs/config changes are the documented non-functional exception.

Remaining risks / notes:
1. LLM routing is probabilistic; strict validation + deterministic fallback and the empty-plan guard keep it honest.
2. Product matching is fuzzy; empty results are reported honestly rather than guessed.
3. In-process readers bypass transport auth, but `/agent/query` is the bearer-protected boundary; daemon-thread deadlines bound the caller's wait, not in-flight work.
4. No git operations were performed (branch/commit/PR left to the developer); no protected path was modified (`.env` read only).

# LangGraph support agent — Sprint 2: live incident tool, auto-routing, recovery (2026-12-05)

Scope changed:
1. `backrooms/services/support_agent/routing.py` (new) — LLM structured classifier (`rag`/`incident`/`both`/`clarify`) with strict field validation and a deterministic UUID/keyword fallback; never fabricates an identifier.
2. `backrooms/services/support_agent/tools/` (new) — `__init__.py` and `incidents.py`: typed read-only incident adapter over the real `services.incidents.service`, discriminated result (`found`/`empty`/`not_found`/`timeout`/`unauthorized`/`unavailable`/`invalid_response`), and an explicit 5.0s deadline (daemon worker thread).
3. `support_agent/state.py`, `nodes.py`, `graph.py` — added route/incident_query/subquestions/tool_result/sources state, classify/lookup/render/fallback/compose/clarify nodes, and the new conditional topology.
4. `support_agent/router.py` — `/agent/query` now requires the existing bearer auth (`get_current_user`); clarify/fallback/composed outcomes return 200, blank 422, graph error 503.
5. `support_agent/tracing.py` — trace schema v2: ordered `sources`, sanitized `route`/`incident_query`/`tool_result`; incident title/description never exported.
6. `support_agent/capture.py` — captures E1-E9, including a real incident UUID for E5/E8 and a controlled timeout for E7.
7. `tests/pipelines/test_agent_evals.py` + fixtures `e5`-`e9` — offline routing/fallback evals; schema accepts v1/v2.
8. Tests: `support_agent/tests/test_routing.py`, `test_tools_incidents.py`, `test_nodes_sprint2.py`, extended `test_graph.py`/`test_tracing.py`/`test_nodes.py`, updated `Inventory-API/tests/test_agent_query.py` (auth), and conftest routing-LLM disable.
9. `docs/langgraph/design.md`, `docs/langgraph/runbook.md`, `docs/langgraph/evidence/*`, `.env.example` (tool deadline + routing flag), and this entry.

What changed:
1. The graph now classifies the question and routes it to RAG, the incident tool, both, or a clarification. Rag-only questions never call the tool; incident-only questions never retrieve; mixed requests run retrieval/generation before the tool and compose both outcomes.
2. The incident tool reads the real incident manager through its service layer (the in-process transport accepted by Part 2), is strictly read-only, and maps every timeout/auth/service/schema/failure outcome to an explicit honest answer. A failed lookup never guesses a status.
3. `/agent/query` is authenticated because it can read live incident data; the endpoint itself stays logic-free and delegates to the compiled graph.
4. Trace schema v2 records the route, ordered sources, validated incident query, and discriminated tool result, while stripping incident titles/descriptions and credentials.
5. Live capture: E1 price ($6,200/up to 15), E2 Marcos approval guardrail, E3 no-knowledge, E4 invalid input, E5 real incident `deaddc73-357d-4050-a6b1-7be02ddee095` → `resolved` / `process_error`, E6 22% headhunting fee via RAG only, E7 controlled timeout → honest fallback, E8 both sources (status + 6-month minimum contract), E9 clarification for `ticket 482`.

Validation performed:
1. `uv run pytest support_agent/tests Inventory-API/tests/test_agent_query.py -q` from `backrooms/services`: 97 passed.
2. `uv run pytest ../../tests/pipelines/test_agent_evals.py -q`: 18 passed (E1-E9 + schema). Output saved to `docs/langgraph/evidence/eval-output-sprint2.txt`.
3. `uv run pytest ../../tests/pipelines/test_rag.py ../../tests/pipelines/test_rag_eval.py Inventory-API/tests/test_knowledge_query.py -q`: 48 passed (existing RAG preserved).
4. `uv run pytest incidents/tests Inventory-API/tests/test_incidents_api.py -q`: 37 passed.
5. Full `uv run pytest -q` from `backrooms/services`: 425 passed.
6. Live capture `PYTHONPATH=".." uv run python -m services.support_agent.capture` produced all nine sanitized traces in fixtures + evidence.
7. Test-coverage rule satisfied: every new tool/routing/node/graph behaviour has happy, edge, and failure tests; documentation/config changes are the documented non-functional exception.

Remaining risks / notes:
1. LLM routing is probabilistic; strict validation + deterministic fallback guarantee a route, and fixtures record the actual live run.
2. The in-process reader bypasses transport auth but the bearer-protected `/agent/query` endpoint is the authorization boundary; the adapter is isolated for a future HTTP swap. Python daemon threads bound the caller's wait, not in-flight work.
3. Inventory lookup remains deferred as agreed; it must reuse the same typing/deadline/fallback/evidence rules.
4. No git operations were performed (branch/commit/PR left to the developer); no protected path was modified (`.env` was read only).

# LangGraph support agent — Sprint 1: explicit RAG graph, checkpoints, traces, evals (2026-12-05)

Scope changed:
1. `backrooms/services/support_agent/` (new) — `__init__.py`, `state.py`, `nodes.py`, `graph.py`, `checkpoints.py`, `tracing.py`, `models.py`, `router.py`, `capture.py`, and `tests/` (`fakes.py`, `test_nodes.py`, `test_graph.py`, `test_checkpoints.py`, `test_tracing.py`).
2. `backrooms/services/support_agent/tests/conftest.py` (new) — in-memory checkpoints and tracing disabled for hermetic tests.
3. `backrooms/services/Inventory-API/main.py` — mounts `/agent/query`, compiles the graph at startup, closes the checkpointer on shutdown.
4. `backrooms/services/Inventory-API/tests/test_agent_query.py` (new) — 6 endpoint tests (including a real-graph end-to-end case).
5. `backrooms/services/Inventory-API/tests/conftest.py` — sets `AGENT_CHECKPOINT_DB=""` and disables LangSmith network tracing for the suite.
6. `tests/pipelines/test_agent_evals.py` (new) — 8 offline saved-trace eval tests (E1–E4 + schema).
7. `tests/pipelines/fixtures/agent_traces/*.json` (new) — sanitized live traces for E1–E4.
8. `docs/langgraph/design.md`, `docs/langgraph/runbook.md`, `docs/langgraph/evidence/*` (new) — design, operating notes, trace exports, and eval output.
9. `backrooms/services/pyproject.toml` + `uv.lock` + `requirements.txt` — added `langgraph` and `langgraph-checkpoint-sqlite`; `support_agent/tests` added to testpaths and `services.support_agent` to coverage; `requirements.txt` regenerated with the documented `uv export` command.
10. `.env.example` — documented LangSmith and agent checkpoint/trace variables. `.gitignore` — ignores `backrooms/services/.runtime/`.

What changed:
1. The graph is a minimal typed state machine (`question`, `context`, `answer`, `outcome`, `error`, `failed_node`) with single-responsibility nodes: `receive_question`, `retrieve_context`, `generate_answer`, plus terminal `invalid_input`, `no_information`, and `safe_error`. Retrieval calls `data.pipelines.rag.retrieve()` exactly once; generation calls `generate_answer(question, context)` with the exact retrieved context. The monolithic `query()` is never used in a node.
2. Real conditional edges route blank input to `invalid_input` (no retrieval), retrieval failures and generation failures to `safe_error`, and empty retrieval to `no_information` (no generation call). Failing nodes record `failed_node` and a sanitized error.
3. The graph is compiled at startup via `get_compiled_graph()`. A topology contract (`GraphContractError`) rejects unknown conditional destinations, and `checked_node`/`validate_state_update` reject out-of-schema node updates (`StateContractError`) because LangGraph does not runtime-type-check `TypedDict` state.
4. Checkpointing is durable via `SqliteSaver` (`AGENT_CHECKPOINT_DB`, default `backrooms/services/.runtime/agent_checkpoints.sqlite`) and in-memory for tests. Tests prove intermediate-state inspection, SQLite close/reopen restart recovery, resume under the same thread id, and thread isolation.
5. LangSmith is the queryable trace backend. `configure_langsmith()` loads the existing `.env` (read-only), maps the repo's `LANGSMITH_TRACING_V2` to the SDK flags, and defaults the project to `nexova-support-agent`. Because the `.env` also defines `LANGSMITH_AGENT_ID`/`LANGSMITH_AGENT_ENVIRONMENT`, the service removes those two variables from its own process so the SDK does not reject a simultaneous project + agent address. Each run carries `agent_run_id`/`thread_id` metadata. The runner also builds a sanitized ordered JSON export (source documents and counts only; no raw chunk text) used by offline evals.
6. `POST /agent/query` validates `{question}` (trim/non-blank/≤2000), invokes the compiled graph through `run_graph`, returns `{answer, run_id}`, maps blank input to 422 and graph failures to a generic 503, and mounts beside the unchanged `POST /knowledge/query`.
7. `capture.py` runs E1–E4 against the real Qdrant/LLM and writes fixtures + evidence. Live answers: E1 "starts at $6,200 USD" for up to 15 people; E2 "requires Marcos Ibáñez's approval" for any fee below 22%; E3 honest `no_information`; E4 invalid-input short-circuit.

Validation performed:
1. `uv run pytest support_agent/tests Inventory-API/tests -q` from `backrooms/services`: 128 passed (38 new agent/endpoint tests; all Inventory-API regressions green).
2. `uv run pytest ../../tests/pipelines/test_agent_evals.py -q`: 8 passed (E1–E4 + fixture schema).
3. `uv run pytest ../../tests/pipelines/test_rag.py ../../tests/pipelines/test_rag_eval.py Inventory-API/tests/test_knowledge_query.py -q`: 48 passed.
4. Live evidence capture (`PYTHONPATH=".." uv run python -m services.support_agent.capture`) against the real Qdrant collection (15 points, 1024-dim cosine) and 4Geeks LLM produced all four traces.
5. LangSmith verification: `nexova-support-agent` contains the captured runs (e.g. invalid-input, no-information, and answered traces), all with `agent_run_id` metadata and no errors.
6. Live `python -m data.eval.eval_rag` from the repository root: Recall@3 = 12/12 = 100% (target 80%).
7. `git diff --check` passed (only the repository's LF→CRLF notices). No protected path was modified; `.env` was read only.

Remaining risks / notes:
1. No git operations were performed (developer chose code + tests only): branch/commit/PR, plus the Part 1 trace and eval upload, remain for the developer.
2. `backrooms/services/requirements.txt` was regenerated, but the backend Docker image has not been rebuilt in this session; rebuild it so the container carries `langgraph`/`langgraph-checkpoint-sqlite`.
3. LangSmith tracing requires a project address; the service now strips the conflicting `LANGSMITH_AGENT_ID`/`LANGSMITH_AGENT_ENVIRONMENT` from its own process. If a future deployment wants agent-address tracing instead, it should unset the project rather than reintroduce both.
4. E3 relies on the live corpus returning no above-threshold context for "What is the capital of France?"; the fixture records the actual run.
5. The SQLite checkpointer is suitable for a single local instance; multi-replica durable storage is a future deployment decision.

# LangGraph two-sprint implementation plan (2026-12-05)

Scope changed:
1. `LangGraph_Sprint_Plan.md` (new, repository root) — plan based on `Langraph1context.md` and `langraph2context.md`.

What changed:
1. Sprint 1 plans the existing RAG migration into separate compiled graph nodes, conditional routing, durable checkpoints, queryable traces, a thin agent endpoint, and offline grounded trace evals.
2. Sprint 2 plans typed authenticated read-only incident lookup, automatic RAG/tool/both routing, a 5.0-second total tool deadline, explicit recovery, additional evals, and optional inventory lookup.
3. Added sequenced tasks, suggested owners, two-week sprint assumptions, exit gates, proposed files/validation commands, separate PR deliverables, risks, and a requirement traceability matrix.
4. Accounted for actual repository differences: `setup`/`embed` live in `data/process/rag.py`, service modules live in `backrooms/services`, incident identifiers are UUIDs, and grounding sources are the existing `docs/company-knowledge-base/` documents.

Validation performed:
1. Reviewed both contexts' implementation, evaluation, and submission checklists against the plan's backlog and traceability matrix.
2. Checked existing RAG functions, knowledge/incident routers, incident response schema, inventory route references, and pricing/objection-handling facts used in proposed evals.
3. `git diff --no-index --check -- NUL "LangGraph_Sprint_Plan.md"` passed (only the repository LF-to-CRLF notice).
4. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1: no functional behaviour changed, so application tests were not run.
5. No protected path was edited; the user's existing modifications to both source contexts were preserved.

Remaining risks / notes:
1. Implementation and all planned runtime validations remain future work; sprint duration assumes backend/AI capacity and QA/reviewer support.
2. Checkpointer compatibility, credential provisioning, and live trace capture must be confirmed during implementation kickoff.
3. Pre-existing memory-bank staleness was reported; current LangGraph contexts and source evidence guided the plan.
# Incident manager — paginate the incident list (2026-12-05)

Scope changed:
1. `uis/backoffice/lib/incident-manager.ts` — added `INCIDENTS_PAGE_SIZE` (30) and a pure `paginate()` helper that clamps invalid/out-of-range pages.
2. `uis/backoffice/components/incidents/IncidentList.tsx` — 30-row pages with "Showing X–Y of N", "Page X of Y", and Previous/Next controls; resets to page 1 on any filter change; controls hidden when there is only one page.
3. `uis/backoffice/app/globals.css` — `.incident-pagination` styles, including a narrow-screen stack rule.
4. `uis/backoffice/app/page.tsx` — inline overview sidebar copy "Incident analyzer" → "Incident manager" for consistency.
5. `uis/backoffice/lib/__tests__/incident-manager.test.ts` — four `paginate` tests (30-per-page slicing, partial last page, exact multiple/empty list, invalid-page clamping).

What changed:
1. Pagination is client-side only: `GET /api/incidents` is unchanged and still returns the full filtered set. `paginate()` clamps page 0/negative/NaN/out-of-range, so a status change that shrinks a filtered list never renders a blank page.
2. Newly logged incidents remain newest-first (so page 1); the operator's page persists until a filter changes.

Validation performed:
1. `npx jest --runInBand` from the repo root: 154 passed across 18 suites (4 new pagination tests).
2. `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean.
3. `npm run lint` in `uis/backoffice` clean; `npm run build` passed and generated `/incidents`.

Remaining risks / notes:
1. Pagination is client-side; if incident volume grows into the thousands, switch to server-side `page`/`page_size` with a small UI change.
2. No backend or API contract change was required; no protected path was modified.

# Centralized Incident Manager — CSV analyser upgraded to browser incident logging (2026-12-05)

Scope changed:
1. `packages/shared/incidents.py` (new) plus `packages/__init__.py` and `packages/shared/__init__.py` — the shared source of truth for CSV validation (moved out of the analyzer), manager enums, lifecycle transitions, CSV→model transforms, and zero-filled summary counting.
2. `scripts/CSV_analyzer/analyze.py` — now imports validation/loading from `packages.shared`; analyzer metrics and console output are unchanged (still 96 valid / 4 invalid).
3. `backrooms/services/incidents/` (new) — `models.py` (`Incident`, `IncidentSeedRef`), `migrations/001_incidents.sql`, `storage.py`, `schemas.py`, `service.py`, `router.py`.
4. `scripts/seed_incidents.py` (new) — idempotent CSV seed with `--dry-run` and console reporting of discarded rows.
5. `Inventory-API/main.py` and `database.py` — mount `/api/incidents`, create the incidents schema on startup, add a generic 500 handler.
6. `uis/backoffice/lib/incident-manager.ts` + `lib/__tests__/incident-manager.test.ts`, `components/incidents/IncidentForm.tsx` / `IncidentList.tsx` / `IncidentSummary.tsx`, rewritten `app/incidents/page.tsx`, nav label, and manager styles in `globals.css`.
7. `backrooms/services/Dockerfile` and `docker-compose.yml` — `packages/` is now copied/mounted so the shared module imports inside containers.
8. Tests: `backrooms/services/incidents/tests/{test_rules,test_incident_seed}.py`, `Inventory-API/tests/test_incidents_api.py`, and the frontend client tests.

What changed:
1. `/api/incidents` exposes `POST` (400 with field-level messages), `GET` list with status/origin/branch/category filters, `GET /{id}` (404), `PATCH /{id}/status` (lifecycle-enforced), and `GET /summary` (all keys zero-filled). All routes require a Bearer token and unexpected errors return a generic 500 message, never a stack trace.
2. The seed maps `OPEN/CLOSED/DISCARDED → open/resolved/discarded` and `TECHNICAL/ACCESS → technical_failure`, `BILLING/HR_QUERY → process_error`, `COMPLAINT → client_complaint`; every row gets `origin=customer`, `branch=central`, and a midnight-UTC `created_at`. The CSV `ticket_id` lives in `incident_seed_refs` so reruns are idempotent while the Incident model stays exactly as briefed.
3. The UI provides the registration form (branch always required and highlighted when `origin=branch`, loading/disabled submit, field-level API errors, clear + confirmation), the list (filters, loading/error/retry/empty states, optimistic status update that reverts on failure), and the summary panel (independent loading/error/retry).

Validation performed:
1. `python -m pytest -q` from `backrooms/services`: 328 passed (37 new incident tests, full suite).
2. `npx jest --runInBand` from the repo root: 150 passed across 18 suites (17 new client tests).
3. `npx tsc --noEmit -p uis/backoffice/tsconfig.json` clean; `npm run lint` in `uis/backoffice` clean.
4. `python scripts/seed_incidents.py --dry-run`: 100 rows, 96 inserted, 4 invalid reported (NXV-000017/43/86/90).
5. `docker compose config -q` passed.
6. Seed totals asserted in tests: status `open 27 / resolved 56 / discarded 13`; category `technical_failure 49 / process_error 35 / client_complaint 12`.
7. Live Supabase run: the Postgres migration applied and the seed inserted 96 incidents; an immediate second run inserted 0 and skipped 96 (idempotent), and `get_summary` returned the exact briefing totals (`open 27 / resolved 56 / discarded 13`, `technical_failure 49 / process_error 35 / client_complaint 12`, origin customer 96, branch central 96).
8. Docker images rebuilt for `suppliers-api`, `inventory-api`, `celery-worker`, and `analyzer-api`; `/app/packages/shared` is present and `packages.shared.incidents` imports inside the container, `/` returns 200, and `GET /api/incidents/summary` returns 401 (router mounted + auth enforced). The `ui` container was restarted and `/incidents` compiled and returned 200.

Remaining risks / notes:
1. RESOLVED — the incident migration and CSV seed were executed against the live Supabase database in-session and verified; no manual seed step remains.
2. The old CSV-upload analyser UI is retired from `/incidents`; `analyzer-api`, `lib/incidents.ts`, and `IncidentReadout.tsx` remain in the tree (dormant) and their tests still pass.
3. No bilingual form copy was added because the backoffice has no i18n layer; the briefing's bilingual clause only applies if one exists.
4. RESOLVED — the backend images carry `packages/` and were rebuilt; `celery-worker`/`analyzer-api` images were rebuilt but those services were not running, so they were left stopped.
5. No protected path was modified (no `CONTEXT.md`, `.env`, `infra/**`, `data/raw/**`, `internal/**`, or `mcps/**`).

# RAG knowledge base — fix: container dropped 4GEEKS_* env vars (2026-12-04)

Symptom: the backoffice `/knowledge` page returned `503 Knowledge base unavailable`, even though host-side RAG queries and the Qdrant collection were healthy.

Root cause (two stacked issues):
1. The running `inventory-api` container was five weeks old: its image predated the RAG dependencies (`openai`, `qdrant-client`) and it had not been recreated after the `.env` / Compose changes. Fixed by rebuilding and recreating the service.
2. After the rebuild, `/proc/1/environ` had the `4GEEKS_*` variables but the uvicorn processes did not. The four names start with a digit, and POSIX `sh` silently drops environment variables whose names are not valid shell identifiers when spawning a child. The service launched uvicorn via `sh -c "cd … && uvicorn …"`, so the credentials never reached the server. `QDRANT_URL` survived because it starts with a letter.

Fix:
1. `docker-compose.yml` `inventory-api` now uses exec-form `command` (`uvicorn main:app …`) with `working_dir: /app/backrooms/services/Inventory-API`, removing the shell intermediary so every `4GEEKS_*` variable reaches uvicorn and its reloader child.
2. Rebuilt the image (installs the RAG deps from `requirements.txt`) and recreated the container (loads the current `.env` and `QDRANT_URL=http://qdrant:6333`).

Validation performed:
1. `/proc` check: the uvicorn process now carries `4GEEKS_API_KEY`.
2. Live `POST /knowledge/query` → `200` with the correct 8-week price answer; an off-topic question → honest refusal; the discount question → Marcos Ibáñez approval guardrail.
3. `docker compose config -q` passed; no recent `inventory-api` errors.
4. The root-cause and fix are documented in `docs/rag/rag-design.md` so the exec-form command is not reverted.

Remaining risks / notes:
1. Keep the exec-form command. Any future `sh -c` wrapper that launches the knowledge service will silently drop `4GEEKS_*` and return 503.
2. This is a configuration/infra change; no new unit tests were required (test-coverage exception #3), and the existing endpoint tests remain valid.

# RAG knowledge base — Phase 6: design document and submission evidence (2026-12-04)

Scope changed:
1. `docs/rag/rag-design.md` (new) — end-to-end RAG design, chunking rationale, embedding/generation models, vector/distance/threshold tuning, API/UI, Recall@3 evidence, operations, and submission evidence.

What changed:
1. Documented the full flow (load → chunk → embed → index → retrieve → prompt → generate → endpoint), the four source documents and the 15-chunk distribution, the payload schema, deterministic ids/idempotency, and the repository map.
2. Justified the 0.35 cosine threshold with live off-topic scores (0.04–0.19) versus relevant scores (0.43–0.64), and recorded the prompt guardrails and the threshold-disabled Recall@3 method.
3. Added submission evidence: example question/answer, collection name, chunk count, one-line chunking summary, and the Recall@3 result.

Validation performed:
1. Live off-topic score probe: 0.039 / 0.132 / 0.193 against the 0.35 cutoff; relevant live hits were ≥0.43.
2. `python -m data.eval.eval_rag` → Recall@3 = 12/12 = 100% (target ≥80%).
3. Documentation-only change: exemption #1 under `.agents/rules/test-coverage.md` (no functional behaviour changed).
4. `git diff --check` clean; no protected path modified.

Remaining risks / notes:
1. Faithfulness is prompt-guarded but not yet automatically scored; a "every number appears in retrieved context" check is a reasonable follow-up.
2. The `/knowledge` UI has not had a manual browser click-through in this session (typecheck/lint/build/unit tests passed).
3. Phase 4–6 changes remain uncommitted for developer review (Phases 1 and 2/3 were committed by the developer).

# RAG knowledge base — Phases 4 & 5: backoffice query UI and Recall@3 eval (2026-12-04)

Scope changed:
1. `uis/backoffice/app/knowledge/page.tsx` (new) — `/knowledge` query interface (question textarea, example prompts, loading/error/answer states).
2. `uis/backoffice/lib/knowledge.ts` (new) — typed `askKnowledgeBase()` client (POST `/knowledge/query`, validates `{answer}`, never surfaces chunks or scores).
3. `uis/backoffice/lib/__tests__/knowledge.test.ts` (new) — 7 client tests.
4. `uis/backoffice/components/backoffice/BackofficeShell.tsx` — Knowledge base nav entry (07).
5. `uis/backoffice/app/globals.css` — knowledge form/answer styles reusing the existing design tokens.
6. `data/eval/test-queries.json` (new) — 12 questions covering all four documents, including four real objections.
7. `data/eval/eval_rag.py` (new) and `data/eval/__init__.py` — Recall@3 harness (unfiltered ranking, 80% target, exit code 1 on miss).
8. `tests/pipelines/test_rag_eval.py` (new) — 12 tests (query-set integrity, relevance matching including line-wrapped phrases, recall math, CLI exit codes).

What changed:
1. The UI posts the trimmed question to the Inventory API knowledge endpoint through `authorizedFetch`, shows a consulting state, surfaces API errors with `role="alert"`, and renders only the generated answer plus the asked question. Retrieval chunks and similarity scores are never displayed.
2. The client rejects blank questions locally, validates the `{answer}` shape, and trims the answer. It reuses the backoffice shell/design system (which is light-only by design, so no separate dark theme was invented).
3. The Recall@3 evaluation retrieves the top 3 with the similarity threshold disabled (`min_score=-1.0`) to measure ranking quality, then requires the expected source and phrase in a hit. Phrase matching normalises whitespace because the Markdown corpus line-wraps mid-phrase.

Validation performed:
1. `npx jest uis/backoffice` → 116 passed across 14 suites (7 new knowledge client tests).
2. `npx tsc --noEmit -p uis/backoffice/tsconfig.json` → clean; `npm run lint` → clean.
3. `npm run build` in `uis/backoffice` → passed; `/knowledge` appears among the 17 generated routes.
4. `pytest tests/pipelines/test_rag.py tests/pipelines/test_rag_eval.py` → 43 passed; backend `test_knowledge_query.py` → 5 passed.
5. Live `python -m data.eval.eval_rag` → Recall@3 = 12/12 = 100% (target 80%). The two initial "misses" were substring artefacts from source line-wrapping, not ranking failures; whitespace normalisation fixed the matcher.

Remaining risks / notes:
1. The UI was typechecked, linted, built, and its data client unit-tested; a manual browser click-through was not performed in this session (it needs the dev stack plus login).
2. The eval measures ranking only; threshold behaviour is validated separately (off-topic questions return no context, so the model refuses).
3. `test-queries.json` is Nexova-specific and should grow with the corpus.
4. Re-run the eval after any chunking, embedding-model, or threshold change.

# RAG knowledge base — Phases 2 & 3: retrieval, generation, query endpoint (2026-12-04)

Scope changed:
1. `data/pipelines/rag.py` (new) — `retrieve()`, `generate_answer()`, `build_messages()`, `query()`.
2. `backrooms/services/knowledge/` (new) — `models.py` (request/response + whitespace validator) and `router.py` (`POST /knowledge/query`).
3. `backrooms/services/Inventory-API/main.py` — mounts the knowledge router next to telemetry/reporting.
4. `tests/pipelines/test_rag.py` — added 15 Phase 2 tests (31 total).
5. `backrooms/services/Inventory-API/tests/test_knowledge_query.py` (new) — 5 endpoint tests.
6. `backrooms/services/pyproject.toml`, `uv.lock`, `requirements.txt` — added `qdrant-client==1.20.0` and `openai==3.63.0`; requirements regenerated with the documented `uv export` command.
7. `docker-compose.yml` — `inventory-api` gets `QDRANT_URL=http://qdrant:6333` and `depends_on: qdrant`.

What changed:
1. `retrieve()` embeds the question with the shared `embed()`, searches with qdrant-client's `query_points` (note: `search()` no longer exists in 1.20), drops every hit below the threshold (`RAG_MIN_SCORE`, default 0.35, overridable), and returns plain payload dicts plus a `score` key. It can legitimately return fewer than `k` — or zero.
2. `generate_answer()` assembles a system prompt in Nexova salesperson voice with hard guardrails: context-only answers, discounts below 22% deferred to Marcos Ibáñez, delivery times as averages except the contractual 6-month replacement guarantee, competitor transparency, and no raw context/score leakage. It calls `4GEEKS_LLM` via `chat.completions`. Empty retrieval still calls the model with an explicit no-context refusal instruction.
3. `query()` is `retrieve()` + `generate_answer()`. The router only calls `query()` and returns `{ "answer": ... }`; chunks and similarity scores never reach the client.
4. Request validation trims whitespace and rejects blank questions (422). Upstream failures map to a safe 503 (`Knowledge base unavailable`).

Validation performed:
1. `data/pipelines/.venv/Scripts/python.exe -m pytest tests/pipelines/test_rag.py -q` → 31 passed.
2. `python -m pytest backrooms/services/Inventory-API/tests/test_knowledge_query.py -q` → 5 passed.
3. Live retrieval/generation against Qdrant + the 4Geeks LLM:
   - "How much does an 8-week training program cost?" → `pricing-model` / Corporate training (0.633) → "$6,200 USD for groups up to 15; larger groups need a custom quote."
   - "What happens if the shortlist does not work for me?" → `objection-handling` (0.639) → one additional search round at no cost, given specific feedback.
   - "Can I get a discount below 22 percent?" → `objection-handling` (0.433) → requires Marcos Ibáñez's approval; no invented discount.
   - "What is the capital of France?" → 0 hits above threshold → honest "knowledge base doesn't have enough information" answer.
   - Answers are valid UTF-8 (verified via `ascii()`; earlier mojibake was only the Windows console codepage).
4. `docker compose config -q` passed.

Remaining risks / notes:
1. `query()` and the endpoint are synchronous; generation can take seconds. FastAPI runs sync handlers in a threadpool, acceptable for the milestone UI.
2. The 0.35 cosine threshold is a starting default; the Phase 5b Recall@3 eval will confirm or retune it. Retrieval already returns fewer than k and zero for off-topic questions.
3. Guardrails reduce but cannot eliminate LLM non-compliance; Phase 5b/6 faithfulness checks validate that numbers come from the retrieved chunks.
4. `backrooms/services/requirements.txt` must be regenerated whenever the RAG dependencies in `pyproject.toml` change; the exact `uv export` command is recorded at the top of that file.

# RAG knowledge base — Phase 1: corpus, chunking, embeddings, Qdrant indexing (2026-12-04)

Scope changed:
1. `data/process/rag.py` (new) — corpus loading, semantic Markdown chunking, `embed()`, and idempotent Qdrant `setup()`.
2. `tests/pipelines/test_rag.py` (new) — 16 unit tests (chunking, embed, setup) with in-memory Qdrant and embeddings fakes; no network/API key required.
3. `data/pipelines/pyproject.toml`, `data/pipelines/uv.lock` — added RAG dependencies via `uv add`: `qdrant-client>=1.20.0`, `openai>=3.63.0`.
4. `docker-compose.yml` — new `qdrant` service (`qdrant/qdrant:v1.20.0`, ports 6333/6334, named volume `qdrant-data`).
5. `.env.example` — documented `QDRANT_URL`, `QDRANT_API_KEY`, `RAG_COLLECTION=nexova_knowledge`, `RAG_MIN_SCORE`, and the four `4GEEKS_*` model/credential vars.

What changed:
1. `load_documents()` reads the four files under `docs/company-knowledge-base/`, keyed by the BRIEFING `source_document` slug; missing or empty sources raise `FileNotFoundError`.
2. Semantic chunking groups blank-line blocks, attaches a `Label:` block to its following list, and splits only substantial standalone list items. Each chunk is prefixed with the document title/section so it stands alone. 15 chunks total: service-lines 4, pricing-model 3, hiring-process-sla 4, objection-handling 4 (every document meets the ≥3 rule).
3. `embed()` uses only `4GEEKS_EMBEDDING_MODEL` through the OpenAI SDK against the LiteLLM gateway (`4GEEKS_BASE_URL` + `/v1`); `4GEEKS_LLM` is reserved for the Phase 2 generation step.
4. `setup()` measures the vector size from the first real embedding, creates collection `nexova_knowledge` (cosine distance) if absent, and upserts chunks with deterministic `uuid5` point ids — re-running overwrites rather than duplicating. `recreate=True` drops/recreates the collection. Upserts are batched.
5. `QDRANT_URL` also accepts an embedded filesystem path or `":memory:"` for offline verification when Docker is unavailable.

Validation performed:
1. `data/pipelines/.venv/Scripts/python.exe -m pytest tests/pipelines/test_rag.py -q` → 16 passed.
2. Live Qdrant smoke test (server v1.20.0, synthetic embeddings to isolate infra): `setup(recreate=True)` created the collection and indexed 15 points with intact payloads; an idempotent re-run stayed at 15 points; the smoke collection was then deleted.
3. `docker compose config -q` passed; the `qdrant` container is healthy on 6333/6334.
4. Real 4Geeks embeddings ran end-to-end after the developer supplied a fresh key: 1024-dim float vectors from `pplx-embed-v1-0.6b`; `python -m data.process.rag --recreate` built `nexova_knowledge` with 15 points at cosine distance, and a scroll confirmed intact payloads.
5. Idempotency on live Qdrant: re-running `setup()` without `--recreate` reported `created: false` and the point count stayed at 15.

Remaining risks / notes:
1. RESOLVED — the expired key was replaced by the developer in-session; live embeddings and indexing now work (1024 dimensions).
2. `.env` was not modified by the agent (the developer supplied the key). New Qdrant/RAG/4Geeks vars are documented in `.env.example`; the existing key names (`4GEEKS_API_KEY`, `4GEEKS_BASE_URL`, `4GEEKS_EMBEDDING_MODEL`, `4GEEKS_LLM`) are what the code reads.
3. `setup()` reads the vector dimension from the first embedding response (1024 for this model) rather than hardcoding it, so swapping the 4Geeks embedding model does not require code changes.
4. Qdrant image is pinned to v1.20.0 to match `qdrant-client` 1.20.0 and avoid a major/minor skew warning.

# Async task queue — DEV-55 Celery + Redis milestone (2026-11-18)

Scope changed:
1. `backrooms/services/task_queue/` (new) — `celery_app.py` (Celery app, Redis broker+result backend from `REDIS_URL`, ACK-after-success via `task_acks_late`+`task_reject_on_worker_lost`, JSON serializers, 90s soft / 180s hard time limits), `tasks.py` (`nexova.analyze_incident_csv`: validates and analyzes a staged CSV; `OSError` autoretries `max_retries=3` with exponential backoff + jitter; exhausted retries record the DLQ in-task with task_id/attempt/error/timestamp; logs task_id, attempt, status, duration per run), `storage.py` + `migrations/001_dead_letter_tasks.sql` (PostgreSQL `task_queue.dead_letter_tasks`, SQLite metadata mirror for tests, RLS + revokes like `job_runner`).
2. `backrooms/services/APIs/analyzer-api.py` — converted the slowest request-cycle operation (incident CSV batch analysis): `POST /api/incidents/analyze` stages the upload as `{task_id}.csv` in `ANALYZER_UPLOAD_DIR`, enqueues with `apply_async(task_id=...)` (message carries only the path), returns `202 {task_id, status: pending}`; new `GET /tasks/{task_id}` (pending/started/success/failure mapped from Celery states), `GET /api/incidents/results/export?task_id=`, `GET /tasks/dead-letter`; lifespan creates the upload dir + DLQ schema.
3. `docker-compose.yml` — new `redis` (7-alpine, `noeviction`, volume), `flower` (mher/flower:2.0.1, port 5555, `FLOWER_UNAUTHENTICATED_API`), `celery-worker` (services image, `-E` events, `working_dir: /app/backrooms`, shared uploads bind mount, container `REDIS_URL` override), `analyzer-api` (port 8002, same shared staging mount).
4. `uis/backoffice/lib/incidents.ts` (new) — typed client: `analyzeIncident` (202 → task_id), `fetchTaskStatus`, `pollTaskStatus` (interval/timeout/now/sleep injectable); `app/incidents/page.tsx` polls until success/failure and exports by task_id; `IncidentReadout` imports the `Analysis` type from lib.
5. `backrooms/services/pyproject.toml` + `uv.lock` + `requirements.txt` — added `celery>=5.7`, `redis`, `flower`; `task_queue/tests` in testpaths, coverage source.
6. `.env` — `REDIS_URL` (host dev), `NEXT_PUBLIC_ANALYZER_API_URL` → port 8002. Root + backrooms READMEs document worker start/stop, Flower, and the retry/DLQ demo.

What changed (design decisions):
1. Slowest-operation selection: the analyzer CSV analysis (up to 10 MB parsed inside the request cycle, inside an `async def`); the pipeline trigger was already async via Prefect and report GETs are indexed DB reads.
2. Messages stay lightweight: only `{staged_path, original_name}` travel through Redis; the worker reads the file from the shared staging dir and removes it on success/permanent failure (kept across retries).
3. Permanent vs transient failures: bad CSV (`ValueError`/`csv.Error`/`UnicodeDecodeError`) fails on the first attempt with `InvalidCsvError`; only `OSError` retries (3x, countdown doubles per attempt, capped 30s, jittered). DLQ move happens in the task body on the final attempt so the original error message survives (Celery's `MaxRetriesExceededError` would drop it).
4. Eager-mode tests drive the worker's redelivery cycle explicitly (`apply(retries=n)`), because Celery eager mode surfaces `Retry` instead of re-executing — verified against celery 5.7 tracer source.
5. `score_counts` is now part of the task result (keys as strings) because the export endpoint reads the JSON result from the backend instead of an in-process global; export reconstructs `Counter`s at the serialization boundary (JSON dicts lack Counter's missing→0 semantics).
6. Celery 5.7 removed the `--app-dir` CLI flag: the worker runs with `working_dir: /app/backrooms` (the celery CLI adds its CWD to sys.path).

Validation performed:
1. `uv run pytest` from `backrooms/services`: 286 passed (26 new/updated across `task_queue/tests` and `APIs/tests`).
2. `npx jest uis/backoffice`: 109 passed across 13 suites (9 new incidents polling tests); `npx tsc --noEmit -p uis/backoffice/tsconfig.json`: clean.
3. Live end-to-end against Docker Redis + Flower and a host worker/API: 202 + task_id → `success` with result → CSV export correct; invalid CSV → `failure` with `InvalidCsvError` detail.
4. Retry/DLQ demo: enqueued with the worker stopped (message survived in Redis), deleted the staged file, started the worker → 4 attempts at ~0s/1s/2s/4s (exponential backoff), `task moved to DLQ attempt=4`, row verified in Supabase `task_queue.dead_letter_tasks` via `GET /tasks/dead-letter`.
5. Flower shows both tasks (one SUCCESS, one FAILURE); `FLOWER_UNAUTHENTICATED_API=true` needed because Flower 2.x requires API auth by default.
6. Supabase was briefly reporting `tenant/user not found` mid-verification (project paused); code degrades gracefully (worker logs, `/tasks/dead-letter` returns 503) and the DB came back up for the DLQ write.

# Nightly telemetry export job — DEV-53 cron milestone (2026-11-02)

Scope changed:
1. `backrooms/services/job_runner/` (new) — `storage.py` (SQLAlchemy Core mirror of `reporting.job_runs` + idempotent `ensure_job_runs_table`), `service.py` (state-machine repository: create/claim/delete/finalize, `has_processing_lock`, `has_completed_for_date`, `recover_stale_runs`, `sanitize_error`), `migrations/001_job_runs.sql` (idempotent DDL: check-constrained status, `(job_name, target_date)` index, RLS + revokes).
2. `scripts/nightly_export.py` (new) — standalone nightly job: `TARGET_DATE` override or previous UTC day, CSV export of `telemetry_events` (half-open UTC window, atomic tmp+`os.replace`, `data/raw/telemetry_YYYY-MM-DD.csv` only when absent), pipeline subprocess trigger (`python data/pipelines/pipeline.py` — the Milestone 6 entry point; the spec's `data.pipelines.telemetry_kpi_daily.run` does not exist in this repo), and `job_runs` bookkeeping with `pending → processing → completed | failed`.
3. `scripts/Dockerfile.nightly` + `scripts/nightly-crontab` (new) — supercronic scheduler image with system-wide pipeline deps (`uv pip install --system`) so the `./data` rw mount cannot shadow a venv (the prefect-worker failure mode); cron `0 3 * * *` UTC.
4. `docker-compose.yml` — new `nightly-scheduler` service (env_file + container Prefect URL override, ro scripts/backrooms mounts, rw `./data` mount, `depends_on: inventory-api, prefect-server`, `restart: unless-stopped`).
5. `backrooms/services/Inventory-API/database.py` — `init_inventory_schema()` now also calls `ensure_job_runs_table` (API startup keeps the table present).
6. `backrooms/services/pyproject.toml` — `job_runner/tests` in `testpaths`, `services.job_runner` in coverage source.
7. Tests: `job_runner/tests/test_service.py` (13) + `test_nightly_export.py` (13, script loaded by file path) + one `Inventory-API` migration test. `scripts/README.md` documents the script and trigger.

What changed:
1. The distributed lock is the `processing` status itself, made race-safe by the partial unique index `ux_job_runs_one_processing` (same pattern as `ux_pipeline_runs_one_active`); a second simultaneous instance aborts silently (claim `IntegrityError` → pending row deleted, exit 0).
2. Idempotency is per `(job_name, target_date)` via a completed row; re-runs log `[skipped]` and exit 0.
3. No zombie rows: any failure finalizes `failed` with a sanitized (300-char) error; hard-killed runs are reclaimed by `recover_stale_runs` (processing rows older than 6 h → failed) before each run.
4. The script is fully independent of FastAPI (own env/engine bootstrap, no `Inventory-API` imports); every log line carries timestamp, job name, and a `[status]` token.

Validation performed:
1. `uv run pytest -q` from `backrooms/services`: 265 passed (238 baseline + 26 job_runner + 1 migration test).
2. `uv run pytest -q` from `data/pipelines`: 24 passed, 8 skipped (unchanged baseline).
3. `docker compose config -q` and `git diff --check` passed (LF→CRLF notices only).
4. Live Supabase run: `pending → processing → completed`, CSV written, pipeline subprocess exit 0. Immediate re-run logged `[skipped] already completed`.
5. Two simultaneous live instances: winner completed, loser logged `[aborted] lost the processing-lock claim race` and exited 0; no zombie row.
6. Failure demo: unreachable `DATABASE_URL` → ERROR log, exit 1, traceback propagated.
7. Backfills via `TARGET_DATE`: 2026-10-25 (0 rows) and 2026-10-27 (16 rows; CSV excerpt with UTC timestamps and JSON tags captured for the PR).
8. Developer approved the `data/raw/**` writes in-session (AGENTS.md protected path).
9. Docker: `nightly-scheduler` image built and the service started; supercronic crash-looped as PID 1 ("Failed to fork exec") and was fixed by adding `dumb-init` as PID 1 (supercronic must run as a child); a `* * * * *` probe job fired at the minute boundary; `docker compose exec nightly-scheduler python scripts/nightly_export.py` ran against the live DB and logged the idempotent skip.

Remaining risks / notes:
1. A failed run cannot persist its `failed` row when the database itself is unreachable; the failure row is guaranteed for mid-run failures (unit-tested).
2. Generated CSVs in `data/raw/` are runtime artifacts and are not committed; the folder is not gitignored by design.
3. `cronjob-context.md` remains untracked (course ticket context, same handling as earlier context files).
4. The next scheduled tick (03:00 UTC) was not awaited; the cron-fire probe plus the in-container script run exercised the same paths.
5. `memory-bank/projectbrief.md` remains stale (pre-existing).

# Container fix — backend image carries data/ and the worker venv survives (2026-10-27)

Scope changed:
1. `backrooms/services/Dockerfile` — now copies `data/` into the backend image; the Compose build context for both backend services moved to the repository root.
2. `docker-compose.yml` — removed the `./data` bind mount from `prefect-worker` (it shadowed the image's Linux virtualenv with the Windows host copy and broke the `prefect` binary on PATH).
3. `.dockerignore` — now excludes `.env` files, the TinyDB auth store, caches, and build artifacts so no secrets reach any image.

What changed:
1. The backend image is now self-sufficient for the reporting module's `data.pipelines` import; standalone `docker run` works without the Compose mount.
2. The worker container runs the image's own Linux virtualenv for Prefect.

Validation performed:
1. Built both images with the Docker daemon running (`nexova-backend-test`, `nexova-worker-test`).
2. Inside the backend image: `from services.reporting.service import get_report, get_latest_run, trigger_run` succeeds; Inventory API main import succeeds with a dummy `DATABASE_URL`; all three `/reporting` paths appear in OpenAPI; `find` confirms no `.env`, `suppliers_db.json`, or `password_resets_db.json` in the image.
3. Inside the worker image: the exact `from data.pipelines.weekly_office_program_performance import queries, status, triggers` import succeeds; CLI help renders; a full ETL run against the live database completed (5 rows, subflows, unchanged recompute).
4. `docker compose build` built all five images; `up -d` started the stack; suppliers-api (8000), inventory-api (8001), and prefect-server (4200) return 200; the worker registered `nexova-data-pipelines` and the deployment; the UI serves on 3000/3001.
5. Through the stack: authenticated KPI read 200 with 5 entries, regular-user trigger 403, and a deployment run (`c55faad7-5f60-4b8e-859c-a8bc48948fa4`) executed by the container worker (58 extracted, 5 loaded, error null).
6. `docker compose config -q` passed. The stack was left running at the end of the session.

Remaining risks / notes:
1. A stale `next start` process from the browser check held port 3000; it was stopped before starting the UI container.
2. The UI container serves both apps on 3000 (website) and 3001 (backoffice) per `uis/start.sh`.

# Sprint 2 — subflows, isolated KPI tests, and business dashboard (2026-10-27)

Scope changed:
1. `data/pipelines/weekly_office_program_performance/subflows.py` (new) — the three critical subflows plus the optional snapshot subflow.
2. `data/pipelines/weekly_office_program_performance/flow.py` — the main flow now coordinates the subflows; added `resume_from`, late-event supersession (fingerprint comparison, `recomputed_weeks`, `supersedes_run_id`), and the non-critical alert subflow.
3. `data/pipelines/weekly_office_program_performance/tasks.py` — `transform_weekly_performance` is now the cached validation/normalization boundary; four domain KPI tasks added (`compute_total_material_cost`, `count_kits_delivered`, `count_shortage_events`, `count_cost_variance_events`).
4. `data/process/weekly_performance/kpi.py` (new) — pure per-KPI functions with explicit malformed-input rejection; `transform.py` now exposes `validate_and_dedupe`; `aggregate.py` now exposes `assemble_week`.
5. `data/pipelines/weekly_office_program_performance/monitoring.py` (new) — freshness/silence/baseline health checks, the health flow, and the optional alert subflow.
6. `data/pipelines/weekly_office_program_performance/run_log.py` — `previous_publication`, `plan_resume`, `decode_target_weeks`, `supersedes_run_id` support, and a `finalize_run` default-fields fix.
7. `data/pipelines/weekly_office_program_performance/extract.py` — dialect-aware source SQL (Postgres `public.` prefix, SQLite default schema) and UTC timestamp normalization for SQLite values.
8. `data/pipelines/pipeline.py` — `--resume-from` and `--health-check` flags.
9. `tests/pipelines/test_pipeline.py` (rewritten) — 22 isolated tests calling the KPI task `.fn` implementations, including the four required hand-calculated cases and defensive/edge coverage.
10. `data/pipelines/weekly_office_program_performance/tests/` — SQLite flow suite (`test_subflows.py` 13 tests, `test_monitoring.py` 9 tests, `test_prefect_behavior.py` updated) plus two new PostgreSQL tests (late-event replacement, multi-week resume).
11. `uis/backoffice/lib/reporting.ts`, `lib/__tests__/reporting.test.ts`, `app/reporting/page.tsx` (new) — typed client, malformed-response validation, week helpers, currency formatting, and the four-table dashboard; `BackofficeShell.tsx` gained the Reporting navigation entry.
12. `data/pipelines/RUNBOOK.md` (new), `data/pipelines/PIPELINE_DESIGN.md` sections 22.5/22.6, `data/pipelines/README.md`, env examples — subflow topology, monitoring rationale (questions 16.4/16.7/16.10), and operating instructions.
13. `data/eval/weekly_performance/sprint2-report.md`, `sprint2-dashboard.png` (new) — sanitized evidence.

What changed:
1. The main flow invokes `extract_weekly_office_program_telemetry_flow`, `transform_weekly_office_program_performance_flow`, `load_weekly_office_program_performance_flow`, and optional `publish_weekly_performance_snapshot_flow` (with `return_state=True`), preserving retries, the one-hour cache, locks, audit identity, atomic loads, and the CLI.
2. The transform subflow runs the four KPI tasks over the cached validated input and then assembles, zero-fills, and reconciles.
3. Resume skips committed weeks and recomputes the failed one; late events record `recomputed_weeks` and `supersedes_run_id`; unchanged recomputes supersede nothing; fingerprints cover all KPI values, dimensions, and event identities.
4. The health flow detects missed runs (8 days), failed runs, stale heartbeats, rejection/reconciliation warnings, unexpected and one-sided office silence, and labels insufficient baselines; alert delivery is a non-critical subflow.
5. The `/reporting` dashboard renders the four exact KPI tables, the returned UTC week, a 12-week completed-Monday selector, per-row EUR/USD money without cross-currency totals, and explicit loading/error/no-report/zero-activity states with a stale-response guard.

Validation performed:
1. `python -m pytest tests/pipelines/test_pipeline.py` under the worker environment: 22 passed.
2. `uv run pytest -q` from `data/pipelines`: 24 passed, 6 skipped (PostgreSQL marker) in 1:44.
3. Disposable PostgreSQL 17 integration suite: 8 passed.
4. `uv run pytest -q` from `backrooms/services`: 238 passed (2 pre-existing deprecation warnings).
5. `npx jest --runInBand` from the repo root: 117 passed across 15 suites (24 new reporting tests).
6. `npm run lint` and `npm run build` in `uis/backoffice`: passed; `/reporting` generated (stale `.next/dev/types` cache cleared before the successful build).
7. Live CLI `python data/pipelines/pipeline.py`: subflow topology executed for both target weeks; run `e9147269-0563-4e20-96ab-4f2c50c4c848` loaded 8 rows, `recomputed_weeks` empty, no supersession.
8. Live `--health-check`: 1 reconciliation warning alert, `baseline_status=available`, `prior_completed_runs=4`.
9. Live trigger: `POST /reporting/pipeline-runs` 202; worker adopted run `23a2b005-f06c-4b32-a98b-06710104b260` (`flow_run_id=0807a191-13de-418d-bfb6-0dbbd6cebd4a`), 58 extracted, 5 loaded; authenticated KPI read 200.
10. Headless Chrome (CDP) rendered real KPI values for 2026-10-19, the zero week 2026-10-12 with the computed-zero card, the 404 week 2026-10-05 with the required wording, and restored 2026-10-19 after reselection; screenshot saved to `data/eval/weekly_performance/sprint2-dashboard.png`.
11. `git diff --check` passed (LF-to-CRLF notices only); no protected path modified; source telemetry unchanged.

Remaining risks / notes:
1. Docker Desktop's daemon was unavailable, so image builds and container runtime checks were not executed; Compose config validates and the local server/worker replicated the topology.
2. No wall-clock scheduler tick was awaited; the manual API trigger exercised the same worker/deployment path.
3. Live late-event/resume demonstrations ran on the SQLite flow suite and the disposable PostgreSQL cluster rather than production rows.
4. `REPORTING_ALERTS_WEBHOOK` was unset during validation, so live alert delivery returned `skipped:no_webhook`; the delivery path is unit-covered.
5. `memory-bank/projectbrief.md` remains stale (pre-existing).

# Sprint 1 — resilient weekly performance pipeline and reporting API (2026-10-27)

Scope changed:
1. `data/pipelines/pipeline.py`, `data/pipelines/prefect.yaml`, `data/pipelines/Dockerfile`, `data/pipelines/start_worker.py`, `data/pipelines/pyproject.toml`, `data/pipelines/uv.lock`, `data/pipelines/.env.example`, `data/pipelines/conftest.py` (new).
2. `data/pipelines/weekly_office_program_performance/` (new) — config, schema, db, extract, load, run log, queries, status, triggers, tasks, flow, and tests.
3. `data/process/weekly_performance/` (new) — pure constants, errors, normalization, aggregation, and transformation.
4. `backrooms/services/reporting/` (new) — router, service, models, storage, migration, and package bootstrap.
5. `backrooms/services/Inventory-API/main.py`, `database.py`, `tests/conftest.py`, `tests/test_reporting_api.py` — reporting router/schema wiring and endpoint tests.
6. `tests/pipelines/test_pipeline.py`, `tests/conftest.py` (new) — isolated KPI tests.
7. `backrooms/services/pyproject.toml`, `uv.lock`, `requirements.txt` — `httpx` promoted to a runtime dependency; reporting coverage added.
8. `docker-compose.yml`, `.dockerignore`, `.env.example`, `Inventory-API/.env.example`, `.gitignore` — pipeline data mount, Prefect server/worker services, and configuration examples.
9. `data/pipelines/PIPELINE_DESIGN.md`, `data/pipelines/README.md` — implementation status, Sprint 1 decisions, and run instructions.
10. `data/eval/weekly_performance/sprint1-report.md` (new) — sanitized validation evidence.

What changed:
1. Implemented the four designed Prefect tasks with explicit I/O, three retries (30/120/300 s) for external I/O, one-hour transform caching keyed by week/input/dimensions/version, and optional `write_eval_snapshot` invoked with `return_state=True`.
2. Implemented extraction from `public.telemetry_events` for the four allowlisted `inventory-api` events, dimension reads from `public.assets`/`public.programmes`, pure deduplication/validation/aggregation/zero-fill/reconciliation, and one-transaction-per-week upserts into `reporting.weekly_office_program_performance`.
3. Added `reporting.pipeline_runs` and `reporting.pipeline_rejected_events`, the active-run unique index, stale-run recovery, checkpoints, heartbeats, quarantine idempotency, and RLS/revokes.
4. Added the reporting API with bearer reads, manager/admin manual triggers, 202 dispatch through the Prefect REST API, API-created run adoption, and explicit 404/409/422/503 handling.
5. Added the `nexova-data-pipelines` process pool and `weekly-office-program-performance` deployment (`0 2 * * 1` UTC, concurrency 1, `weeks=2`), plus Compose services and a repo-root data mount for the API.
6. Added 16 isolated KPI tests, 12 reporting API tests, 2 real Prefect cache/state tests, and 6 PostgreSQL integration tests.

Validation performed:
1. `python -m pytest tests/pipelines/test_pipeline.py` under the worker environment: 16 passed.
2. `uv run pytest -q` from `backrooms/services`: 238 passed (2 pre-existing deprecation warnings), including the 12 new reporting endpoint tests and existing telemetry regressions.
3. `uv run pytest -q` from `data/pipelines`: 2 passed, 6 skipped (PostgreSQL marker) in 19.71 s.
4. Disposable PostgreSQL 17 integration suite: 6 passed, covering JSONB extraction, upsert identity/idempotency, mid-load rollback, active-run uniqueness, advisory locking, and migration idempotency/RLS.
5. Live CLI: `python data/pipelines/pipeline.py` loaded 8 rows across 2026-10-12 (3 zero rows) and 2026-10-19 (5 rows); an explicit-week run loaded 5. Repeated runs preserved the five KPI row IDs and found zero duplicates; `transform_weekly_performance` was `Cached(type=COMPLETED)`.
6. Live KPI reconciliation for 2026-10-19: 58 extracted/deduplicated, 0 rejected; source counts 35 inbound, 19 outbound, 3 threshold, 1 variance; KPI totals 4403.00 material cost, 19 kits, 3 shortages, 1 variance. `test-programme` remained visible with an `unknown_programme_ids` warning.
7. Optional failure: `--fail-snapshot` produced `eval_snapshot_failed` while the flow completed and published.
8. Live endpoints: authenticated KPI GET 200 (5 entries, numeric money), unauthenticated 401, latest-run GET 200, manager POST 202, worker adopted `run_id=7b03703b-49bb-4614-b331-05bfe26859f7` / `flow_run_id=f8d2c723-d4d4-423f-80ef-495f69a9be77`, status `completed_with_warnings`, 58 extracted, 5 loaded, error null; authenticated KPI read after completion 200.
9. `docker compose config -q`, `git diff --check`, and protected-path checks passed; `public.telemetry_events` remained 65 rows (60 inventory-api + 5 backoffice) and no source row changed.

Remaining risks / notes:
1. Docker Desktop's daemon was unavailable, so Compose image builds and container runtime checks were not executed; PostgreSQL integration used a disposable local PostgreSQL 17 cluster and Prefect ran as a local server/worker process.
2. The deployment schedule was inspected but no wall-clock scheduler tick was awaited; the manual API trigger exercised the same worker/deployment path.
3. Live data contains one completed activity week, so the two-week default includes an empty week handled by dimension zero-fill.
4. The tracked `data/pipelines/ETL-plan-context.md` is deleted and `docs/ETL/` contains context copies; this move does not belong to the implementation and was left untouched.
5. `memory-bank/projectbrief.md` remains stale (pre-existing).

# ETL two-sprint implementation plan (2026-10-26)

Scope changed:
1. `data/pipelines/ETL_SPRINT_PLAN.md` (new) — implementation backlog based on both ETL contexts, `PIPELINE_DESIGN.md`, and `ETL-company-Briefing.md`.

What changed:
1. Sprint 1 covers the resilient Prefect ETL, exact KPI schema/calculations, one-hour transform caching, optional-task failure tolerance, idempotent loads, run logging, CLI, three reporting endpoints, and worker/schedule integration.
2. Sprint 2 covers at least three reusable domain-named subflows, an optional snapshot subflow, isolated transformation-task tests at `tests/pipelines/test_pipeline.py`, the mandatory `/reporting` backoffice dashboard, and operational recovery/observability verification.
3. Added sequenced work items, dependencies, suggested ownership, acceptance gates, validation commands, hand-calculated KPI examples, and a requirement traceability matrix for both contexts.
4. Flagged implementation decisions including session advisory locks versus transaction pooling, cache invalidation for late data, API-created run adoption, data-quality thresholds, and the design's earlier entrypoint/test-layout differences.

Validation performed:
1. Reviewed both contexts' requirement/evaluation checklists against the plan. `etl-context2.md` was initially empty, then saved by the user and re-read; the final plan incorporates its subflow, isolated-test, and mandatory dashboard requirements.
2. Confirmed the plan preserves the exact required CLI and pytest commands, all three endpoint paths, four KPI names/semantics, destination grain, UTC cadence, and currency separation.
3. `git diff --no-index --check -- NUL "data/pipelines/ETL_SPRINT_PLAN.md"` passed with only the repository LF-to-CRLF notice.
4. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1: no functional behavior changed, so application tests were not run.
5. No protected path was edited; the user's two source context files were preserved.

Remaining risks / notes:
1. Implementation is future work. Two two-week sprints assume shared pipeline/backend/frontend capacity and require re-estimation for a single implementer.
2. Kickoff decisions are listed in the plan; the existing design itself was not rewritten during planning.
3. `memory-bank/projectbrief.md` remains stale, and `techContext.md` incorrectly calls the populated root context a placeholder; the current ETL sources guided this plan.

# Business Performance Pipeline design (2026-10-26)

Scope changed:
1. `data/pipelines/PIPELINE_DESIGN.md` (new) — design document for the weekly business performance pipeline. No orchestration code, migrations, tests, or dependencies were added.

What changed:
1. Documented the current telemetry state and the business gap: `public.telemetry_events` captures the four required inventory events, but the existing `GET /telemetry/report` and `backrooms/services/telemetry/analysis.py` only answer engineering volume, error-share, and page-load questions.
2. Defined the purpose and four KPIs from `ETL-company-Briefing.md`: weekly material cost per office/programme, kits delivered, shortage frequency, and cost-variance frequency, with the grain `(office, programme_id, week_start)` and Monday UTC weeks.
3. Specified extraction from `public.telemetry_events` (four event types, `service='inventory-api'`, UTC windows), dedup by `tags._meta.eventId`, validation/quarantine, zero-fill from the real office/programme spine, and no currency conversion.
4. Specified the exact `reporting.weekly_office_program_performance` DDL from the briefing, the idempotent `ON CONFLICT (office, programme_id, week_start)` upsert, and the full-week transactional recompute after a load failure.
5. Designed the `reporting.pipeline_runs` execution log (26 fields with justification) and `reporting.pipeline_rejected_events` quarantine table, including heartbeats, checkpoints, concurrency locks, stale-run recovery, and late-event recompute/backfill.
6. Mapped the pipeline to Prefect: `weekly_office_program_performance_flow`, four tasks, states, blocks, a Monday 02:00 UTC schedule, and an optional daily reconcile deployment.
7. Designed the new `backrooms/services/reporting/` module (the monorepo implementation of the milestone's logical `services/reporting/`) with the three required endpoints and their `data/pipelines/` functions, plus the Docker/Compose and import-path changes the implementation will need.
8. Added observability, reconciliation, security/PII rules, future test strategy, risks, and a milestone traceability matrix.

Validation performed:
1. Verified the design file exists at `data/pipelines/PIPELINE_DESIGN.md` with all required identifiers: destination table, three endpoint paths, four event types, `reporting.pipeline_runs`, Prefect flow/tasks, `week_start`, `EUR`, and `USD`.
2. Compared the destination DDL against `ETL-company-Briefing.md` section 5: column names, types, defaults, and `unique (office, programme_id, week_start)` match exactly.
3. Markdown structure check: 21 top-level sections, 44 balanced code fences, no TODO/TBD/FIXME placeholders, and no trailing whitespace.
4. No protected path was modified. `git status --short` shows only the two untracked briefing/context files, the new design file, and this progress entry. `CONTEXT.md`, `company-choice.md`, `data/raw/**`, `infra/**`, `internal/**`, `mcps/**`, and `.env` are untouched.
5. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1: no functional code changed, so no application tests are required.

Remaining risks / notes:
1. Implementation is future work in Part 2. The design flags the missing `received_at` ingestion timestamp, the Docker/Compose `./data` mount needed for `backrooms/services/reporting` to import `data.pipelines`, the `kits_delivered_count` semantic confirmation with Laura/Elena, and the no-cache default for the KPI endpoint.
2. No commit was made. The design file and progress entry remain in the working tree for review.

# Telemetry Sprint 3 — cached technical report and dashboard (2026-10-23)

Scope changed:
1. `backrooms/services/telemetry/analysis.py` (new) — SQL-to-Pandas pipeline with `events_per_day`, `error_rate_by_type`, and `page_load_latency_by_day`.
2. `backrooms/services/telemetry/router.py` — `GET /telemetry/report`, UTC period resolution, 60-second result/default-window caches, and `503` database-failure handling.
3. `backrooms/services/telemetry/models.py` — `ReportPeriod` and `TelemetryReportResponse`.
4. `backrooms/services/telemetry/constants.py` — report cache TTL and default-window constants.
5. `backrooms/services/pyproject.toml`, `uv.lock`, `requirements.txt` — added Pandas 3.1.0 with its NumPy/date dependencies. Developer approved this dependency change.
6. `backrooms/services/telemetry/tests/test_analysis.py` (new) — metric happy/edge/failure coverage.
7. `backrooms/services/Inventory-API/tests/test_telemetry_report.py` (new) — endpoint period, cache, and failure coverage.
8. `backrooms/services/Inventory-API/tests/conftest.py` — clears the report/default-window caches per test.
9. `uis/backoffice/lib/telemetry-report.ts` (new) — typed report contract and `fetchTelemetryReport()`.
10. `uis/backoffice/app/telemetry/page.tsx` (new) — engineering dashboard with period picker, three metric tables, and loading/empty/error states.
11. `uis/backoffice/lib/__tests__/telemetry-report.test.ts` (new) — report-fetch happy/edge/failure coverage.
12. `uis/backoffice/components/backoffice/BackofficeShell.tsx` — added the Telemetry navigation entry.
13. `docs/telemetry/telemetry-plan.md` — Sprint 3 period, cache, and metric-population contract.
14. `docs/telemetry/sprint3-report.md` (new) — live-data report sample, cache evidence, technical-event evidence, and limitations.

What changed:
1. Added a pure Pandas analysis pipeline. Each metric filters `timestamp` and `event_type` in SQL, refines `tags`/types in Pandas, calls `pd.to_datetime(..., utc=True)` before grouping, and returns JSON-safe records. `error_rate_by_type` uses the full declared daily population as its denominator and stored `level='error'` as its numerator; warn-level business rejections are not counted as errors.
2. Added `GET /telemetry/report` with optional ISO 8601 bounds, inclusive-start/exclusive-end UTC windows, a seven-day default, single-bound seven-day anchoring, `422` for malformed/reversed/empty ranges, and a typed `{ period, metrics }` response.
3. Added a 60-second `TtlCache` keyed by the resolved `(start, end)` pair plus a 60-second cached resolved default window. Cache hits skip all pipeline calls; failures return `503` and are not cached.
4. Added the `/telemetry` backoffice dashboard, reusing the existing inventory card/table styles, with date inputs, active period display, and per-metric tables.
5. Generated a genuine technical event through the real backoffice: headless Chrome loaded `/login`, an uncaught `Error` was scheduled in the page, the existing telemetry error listener emitted `frontend_error_captured`, and `POST /telemetry/events` returned `200`. The row is stored at `level='error'` with a sanitised message. No telemetry row was fabricated.

Validation performed:
1. `uv run pytest -q` from `backrooms/services`: 226 passed (2 pre-existing deprecation warnings).
2. `npx jest --runInBand` from the repository root: 93 passed across 14 suites.
3. `npm run lint` and `npm run build` in `uis/backoffice`: passed; `/telemetry` generated alongside the existing 16 routes.
4. Live Supabase report: HTTP `200` with real business, navigation, error, and latency metrics. Final table count was 64 rows; `page_view` was 3 and `frontend_error_captured` was 1 (Oct 23 error share = 1/3).
5. Live dashboard browser check: `/telemetry` rendered the real period and metric tables; the Inventory API log recorded `POST /telemetry/events` `200` and `GET /telemetry/report` `200`.
6. `git diff --check`: repository LF-to-CRLF notices only.
7. Protected paths: only the developer-approved `pyproject.toml`, `uv.lock`, and `requirements.txt` changed. No `.env`, `CONTEXT.md`, `infra/**`, `data/raw/**`, `internal/**`, or `mcps/**` edit was made.

Remaining risks / notes:
1. The report cache is process-local; multiple Uvicorn workers would each hold their own 60-second copy.
2. `error_rate_by_type` is a captured-event error share, not a failed-request rate, and it excludes warn-level business rejections by design.
3. The live page-load latency population is thin (three samples: `/inventory/products`, `/login`, `/telemetry`); the metric is honest but not yet a broad baseline.
4. The optional `auth_failure_rate` metric remains unavailable because Sprint 1 deferred `login_succeeded` / `login_failed` capture. The optional dashboard was implemented.
5. Pandas increases the backend image size; the Docker requirements export now includes Pandas, NumPy, `python-dateutil`, and `tzdata`.
6. Duplicate telemetry rows remain possible by design; report metrics count stored rows, not unique `eventId` values.
7. The Docker image was not rebuilt because the Docker daemon was unavailable in this session; `requirements.txt` was regenerated from the lockfile and includes Pandas/NumPy for the image build.

# Telemetry Sprint 2 — validate individually and persist in Supabase (2026-10-21)

Scope changed:
1. `backrooms/services/Inventory-API/migrations/002_telemetry_events.sql` (new) — eight-column table, three indexes, RLS, and anon/authenticated revokes.
2. `backrooms/services/telemetry/storage.py` (new) — telemetry table metadata, service/level/value/message mapping, sanitisation, reserved `_meta`, bulk insert, and dialect-aware table setup.
3. `backrooms/services/telemetry/catalog.py` (new) — full 22-event catalogue, emitters, schema versions, required/allowlist parity, type/enum/min/max validation, and nullable exceptions.
4. `backrooms/services/telemetry/models.py` — loose `TelemetryBatch.events` and `{received, stored, rejected}` response; `TelemetryEvent` unchanged.
5. `backrooms/services/telemetry/router.py` — per-item model/catalogue validation, partial rejection, single bulk insert, 503 rollback path.
6. `backrooms/services/telemetry/emitter.py` — now validates through the static catalogue.
7. `backrooms/services/Inventory-API/database.py` — startup migration/table setup for Postgres and SQLite.
8. Tests: `Inventory-API/tests/test_telemetry_endpoint.py` rewritten; `telemetry/tests/test_catalog.py` added; `telemetry/tests/test_emitter.py` updated.
9. `docs/telemetry/telemetry-plan.md` — Sprint 2 storage mapping, `_meta`, sanitisation, duplicate semantics, indexes, access, and migration path.
10. No `uis/backoffice` file changed in Sprint 2.

What changed:
1. Replaced the validating stub with a real endpoint that accepts a loose `{ "events": [...] }` envelope, validates each item with the unchanged `TelemetryEvent` plus the static catalogue, and persists valid siblings even when others are rejected.
2. Added one bulk `INSERT` per valid batch in one transaction; all-invalid batches perform no database call; database failures roll back and return `503`.
3. Added `telemetry_events` in the confirmed Supabase project with `id uuid default gen_random_uuid()`, `timestamptz`, `service`, `event_type`, `level`, nullable `numeric value`/`text message`, and `jsonb tags`; exactly the timestamp, event-type, and GIN-tags indexes.
4. Mapped `web` to `backoffice`, preserved API services, mapped error/warn/info levels, stored documented numeric `value` fields, sanitised error messages, stripped query strings, and stored reserved envelope metadata under `tags._meta`.
5. Enabled RLS and revoked `anon`/`authenticated`; the backend uses direct database credentials.
6. Documented duplicate-delivery semantics: retries/Beacon can create duplicate rows, and no exactly-once guarantee or unique constraint is claimed.

Validation performed:
1. `uv run pytest -q` from `backrooms/services`: 205 passed (2 pre-existing deprecation warnings).
2. `npx jest --runInBand` from the repository root: 85 passed across 13 suites; backoffice lint and build passed.
3. Live Supabase migration inspection: eight columns, three required indexes plus the primary-key index, `rls enabled = true`, and no `anon`/`authenticated` grants.
4. Live mixed-batch smoke: `{"received":3,"stored":1,"rejected":2}` with the valid page view persisted.
5. Live real-workflow data: 61 stored rows at the final check — 35 `inbound_order_created`, 19 `outbound_order_created`, 2 `outbound_order_rejected`, 3 `stock_threshold_triggered`, 1 `kit_cost_variance_detected` (97.53% variance), and 1 `page_view`. The controlled generation run produced the first 29; additional backoffice/API activity arrived during verification. All 61 rows have distinct `eventId` metadata values.
6. `git diff --check`: repository LF→CRLF notices only.
7. No protected path modified in Sprint 2. `.env`, `CONTEXT.md`, `infra/**`, `data/raw/**`, `internal/**`, `mcps/**`, and lockfiles were untouched.

Remaining risks / notes:
1. Duplicate telemetry rows are intentionally possible; `tags._meta.eventId` is available for a future dedupe policy.
2. `tags._meta` is reserved storage metadata; Sprint 3 report extraction must ignore it.
3. The Postgres migration is applied on Inventory API startup and is idempotent; SQLite tests use equivalent SQLAlchemy metadata. Production should still adopt Alembic before schema churn grows.
4. `service_role` retains server-side grants on the table; browser/anon access is revoked and the frontend has no Supabase client.
5. Legacy cost history/zero-cost rows can affect early variance interpretation; live variance evidence is 97.53% against the historical mean.

# Telemetry Sprint 1 — capture and validate events (2026-10-21)

Scope changed:
1. `backrooms/services/telemetry/` (new) — `constants.py`, `models.py`, `router.py`, `emitter.py`, and `tests/test_emitter.py`.
2. `backrooms/services/Inventory-API/main.py` — registers the telemetry router.
3. `backrooms/services/Inventory-API/models.py`, `schemas.py`, `database.py`, `seed.py` — programmes, `min_stock`, inbound cost/currency, category migration, legacy-schema upgrade.
4. `backrooms/services/Inventory-API/routers/inventory.py` — backend-canonical business events, threshold/variance checks, rejection hooks, direct-edit 405 stubs.
5. `backrooms/services/Inventory-API/tests/` — `test_telemetry_endpoint.py`, `test_inventory_telemetry.py`, `test_migration.py`; updated `conftest.py`, `test_inventory.py`, `test_seed.py`.
6. `uis/backoffice/lib/telemetry/` (new) — `constants.ts`, `catalog.ts`, `session.ts`, `sanitize.ts`, `telemetry.ts`, `page-view.ts`, `error-listeners.ts`, `validation.ts`.
7. `uis/backoffice/components/telemetry/` (new) — `TelemetryBootstrap.tsx`, `PageViewTracker.tsx`.
8. `uis/backoffice/app/layout.tsx`, `components/auth/AuthGuard.tsx`, `lib/auth/client.ts`, `lib/auth/session.ts`, `lib/inventory.ts`, inventory inbound/outbound/products pages — lifecycle mounting, correlation headers, session rotation, cost/currency UI, per-asset thresholds, client validation events.
9. `uis/backoffice/lib/__tests__/` — five new telemetry suites plus updated `inventory.test.ts`.
10. `docs/telemetry/telemetry-plan.md`, `event-schemas.json`, `sprint1-coverage.md` (new) — frozen Sprint 1 transport/session/ownership contract and coverage checklist.
11. `.env.example`, `uis/backoffice/.env.example`, `Inventory-API/.env.example`, `docker-compose.yml` — telemetry endpoint configuration examples.
12. `backrooms/services/pyproject.toml` — telemetry tests and coverage source.

What changed:
1. Implemented the agreed Sprint 1 decisions: Inventory API is the telemetry host; the backend is canonical for the five mandatory inventory events and `outbound_order_rejected`; the frontend emits only navigation, errors, network failures, and client validation; authentication events and Web Vitals are deferred.
2. Added a reusable `TelemetryEvent` envelope, `POST /telemetry/events` validating stub (`{ "events": [...] }` → `{ "received": N }`, no persistence), and a process-local emitter with 20-event/10-second batching, exponential retries, and request/session correlation adoption.
3. Added Nexova programmes, category migration, `min_stock`, inbound `unit_cost`/local `currency`, a legacy-schema upgrade path, and a refreshed seed (6 materials, 3 programmes, inbound/outbound history).
4. Added the frontend `track()` service with in-memory session rotation, automatic envelope fields, allowlists/required keys, 10-second/20-event batching, `visibilitychange` Beacon flush with fallback, in-flight separation, and bounded retries.
5. Instrumented central page views (query stripped), uncaught errors/rejections (sanitised and throttled), network failures (throttled), and inbound/outbound client validation. No business event is re-emitted by the browser.

Validation performed:
1. `uv run pytest -q` from `backrooms/services`: 181 passed (2 pre-existing deprecation warnings).
2. `npx jest --runInBand` from the repository root: 85 passed across 13 suites.
3. `npm run lint` and `npm run build` in `uis/backoffice`: passed; all 16 routes generated.
4. Telemetry schema validation: `event-schemas.json` parses, every draft-07 schema compiles, and all 22 hypothesis/decision strings remain consistent with `telemetry-plan.md`.
5. `git diff --check`: only the repository's LF→CRLF notices; no whitespace errors.
6. Developer-approved protected `.env` edits: corrected `NEXT_PUBLIC_TELEMETRY_ENDPOINT` in the root `.env` and the stale key in `Inventory-API/.env`; recreated the UI/API containers. `docker inspect` confirms the UI receives `http://localhost:8001/telemetry/events` and the Inventory API receives the same `TELEMETRY_ENDPOINT`.
7. Live receiver smoke: `POST /telemetry/events` returned `{"received":1}` and the Inventory API logged `200 OK`.
8. No other protected path modified. `CONTEXT.md`, `infra/**`, `data/raw/**`, `internal/**`, `mcps/**`, and lockfiles were untouched.

Remaining risks / notes:
1. Browser DevTools evidence (a 200 batch screenshot and representative payloads) still needs a manual run; the exact steps are recorded in `docs/telemetry/sprint1-coverage.md`.
2. RESOLVED — the developer approved and corrected `TELEMETRY_ENDPOINT` / `NEXT_PUBLIC_TELEMETRY_ENDPOINT` in the protected root and Inventory-API `.env` files, and the containers were recreated. The live receiver smoke returned `{"received":1}`.
3. The startup schema upgrade is an idempotent development bootstrap, not a migration framework. Adopt Alembic before this becomes production-critical.
4. The backend emitter posts to `TELEMETRY_ENDPOINT` from a background thread; if the endpoint is this same Inventory API process, delivery is deferred or concurrent but not blocking the write path.
5. Sprint 2 must replace the strict `TelemetryBatch` body with a loose outer envelope and per-event validation, and must add the telemetry table; the frontend contract and endpoint URL are intentionally stable.
6. The frontend session is in memory by design, so a hard reload starts a new anonymous session and re-binds to the token. This matches the frozen contract but changes session ids across reloads.
7. Legacy inbound rows are backfilled with `unit_cost = 0`; the first post-migration cost-variance calculation can be biased downward until real cost history accumulates. The migration is exercised on SQLite only, not against the live Supabase project.
8. The telemetry receiver and emitter are process-local; multi-worker deployments would need a shared queue/sink rather than the current in-memory buffer.

# Telemetry three-sprint delivery plan (2026-10-21)

Scope changed:
1. `telemetry-sprint-plan.md` (new, repository root) — sequenced capture, storage,
   and technical-report sprints based on `telemetry1-context.md`,
   `telemetry2-context.md`, and `telemetry3-context.md`.

What changed:
1. Added ordered work items, dependencies, acceptance criteria, validation cases,
   evidence requirements, optional activities, and completion gates for each sprint.
2. Mapped the plan to Nexova's existing briefing and schema catalogue, including
   all five mandatory inventory events and the cross-cutting technical baseline.
3. Recorded Sprint 1 decisions needed to reconcile transport cadence, business-event
   ownership, session lifecycle, authentication schemas, and performance sampling.

Validation performed:
1. Reviewed coverage against all three context checklists and the existing telemetry
   briefing/plan; confirmed the storage and reporting handoff requirements are scheduled.
2. `git diff --no-index --check -- NUL telemetry-sprint-plan.md` passed after removing
   Markdown hard-break trailing spaces (only the repository's LF-to-CRLF notice remains).
3. Documentation-only exemption under `.agents/rules/test-coverage.md` exception #1:
   no functional behavior changed, so application tests were not required.
4. No protected paths modified; the three existing untracked source contexts were preserved.

Remaining risks / notes:
1. Implementation is future work. Sprint 1 contract decisions and inventory enabling
   changes must be completed before capture can satisfy every mandatory event.
2. Two-week sprint lengths are planning assumptions, not confirmed team commitments.
3. `projectbrief.md` remains stale; `techContext.md` also incorrectly calls the now-populated
   root `CONTEXT.md` a placeholder. Current source documents guided this plan.

# parseApiError de-duplication (2026-10-18)

Scope changed:
1. `uis/backoffice/lib/api/errors.ts` (new) — shared `parseApiError`.
2. `uis/talent-pipeline-tracker/lib/api/errors.ts` (new) — shared `parseApiError`.
3. Removed the local copies from `backoffice/lib/inventory.ts`, `backoffice/lib/suppliers.ts`,
   `backoffice/lib/auth/session.ts`, and `talent-pipeline-tracker/lib/auth/session.ts`;
   all now import the shared module.
4. `backoffice/app/suppliers/page.tsx`, `backoffice/components/suppliers/SupplierRegistrationForm.tsx`
   — import `parseApiError` from `@/lib/api/errors`.
5. `backoffice/lib/__tests__/inventory.test.ts`, `talent-pipeline-tracker/__tests__/session.test.ts`
   — updated imports to the shared module.

What changed:
1. Four identical `parseApiError` copies collapsed to one per app (3 → 1 in backoffice,
   1 → 1 in tracker). No behaviour change.
2. `talent-pipeline-tracker/lib/api/client.ts` `parseApiErrorBody` left untouched: it is a
   distinct raw-body + status-fallback variant, not a duplicate of `parseApiError`.

Validation performed:
1. `npx jest` (repo root): 32 passed across 5 suites.
2. `npm run lint` + `npm run build`: passed for `uis/backoffice` and
   `uis/talent-pipeline-tracker` (all routes generated; no warnings).
3. No protected path modified.

Remaining risks / notes:
1. `parseApiErrorBody` in the tracker `lib/api/client.ts` still overlaps conceptually with the
   shared helper; merging would require reconciling the `trim()`/status-fallback behaviour.

# Caching & optimisation implementation (2026-10-18)

Implemented the recommendations from `CACHING_REPORT.md` §5.

Scope changed:
1. `backrooms/services/cache.py` (new) — thread-safe `TtlCache` (get/set/invalidate/clear).
2. `backrooms/services/Supply_directory_API/routes/suppliers.py` — cached `GET /suppliers`
   (key includes country/category, TTL 30s); invalidated on create/rate/status/delete.
3. `backrooms/services/Inventory-API/routers/inventory.py` — cached `GET /inventory/products`
   (TTL 15s); invalidated on product/inbound/outbound writes.
4. `backrooms/services/conftest.py`, `Inventory-API/tests/conftest.py` — per-test cache-clear
   fixtures wired into `client`/`inventory_client` (prevents cross-test cache leaks).
5. `backrooms/services/Supply_directory_API/tests/test_cache.py` (new) — `TtlCache`
   happy/edge/failure + supplier list invalidation test.
6. `backrooms/services/Inventory-API/tests/test_inventory.py` — added order-write
   invalidates-products-cache test.
7. `uis/backoffice/lib/suppliers.ts` (new) — shared supplier types/constants +
   `parseApiError` + `isRenewalWithin60Days`.
8. `uis/backoffice/components/incidents/IncidentReadout.tsx` (new) and
   `components/suppliers/SupplierRegistrationForm.tsx` (new) — extracted for lazy loading.
9. `uis/backoffice/app/incidents/page.tsx`, `app/suppliers/page.tsx` — `next/dynamic` imports;
   `suppliers` also gained the `renewalSoonById` useMemo and module-level `moneyFormatter`.
10. `uis/website/app/application/page.tsx`, `uis/talent-pipeline-tracker/app/candidates/[id]/page.tsx`
    — removed trivial `useMemo`s.
11. `uis/backoffice/lib/__tests__/suppliers.test.ts` (new) — `isRenewalWithin60Days`
    happy/edge/failure.
12. `CACHING_REPORT.md` — added "Implementation status" section.

What changed:
1. `GET /suppliers` and `GET /inventory/products` now serve from an in-memory TTL cache and
   are invalidated on every write route that mutates their underlying data.
2. Two heavy/conditional backoffice sections are code-split via `next/dynamic` with loading
   fallbacks; the supplier renewal-date computation is memoised on `[suppliers]`; three
   trivial memoisations removed.

Validation performed:
1. `uv run pytest` (backrooms/services): 148 passed (was 140; +8 cache/invalidation tests).
2. `npx jest` (repo root): 32 passed across 5 suites (+4 suppliers tests).
3. `npm run lint` + `npm run build` passed for `uis/backoffice`, `uis/website`, and
   `uis/talent-pipeline-tracker` (all routes generated).
4. No protected path modified (`.env`, `CONTEXT.md`, `infra/**`, `data/raw/**`, lockfiles
   untouched).

Remaining risks / notes:
1. Cache is process-local (single-worker dev model); multi-worker/Redis requires replacing
   `backrooms/services/cache.py` with a shared store.
2. RESOLVED — `parseApiError` was unified into `lib/api/errors.ts` per app (see the
   de-duplication entry above); only the tracker's distinct `parseApiErrorBody` variant remains.

# Caching & optimisation audit (2026-10-18)

Scope audited: `uis/` and `backrooms/services/` against `caching-optimization-context.md`.

What changed:
1. `CACHING_REPORT.md` (new, repo root) — evidence-based audit with the four required
   sections (frontend decisions, backend decisions, tradeoffs, what was not cached).

Findings (audit-only, no code changed):
1. Backend: no caching exists today. Recommended targets — `GET /suppliers` (TinyDB
   read-all + filter, TTL 30s) and `GET /inventory/products` (3 queries incl. grouped
   aggregates, TTL 15s), both invalidated on their write routes. Personalised/request-scoped
   endpoints (`login`, `me`, `profiles/me`, `users/{id}`) explicitly excluded.
2. Frontend: no `next/dynamic`/`React.lazy` anywhere. Recommended lazy-load targets —
   backoffice incident readout (`incidents/page.tsx:96-158`) and supplier registration form
   (`suppliers/page.tsx:558-716`). Real `useMemo` target — supplier renewal-date computation
   (`suppliers/page.tsx:116-135,477`) keyed on `[suppliers]`; three existing memoisations are
   trivial and flagged for removal.

Validation performed:
1. Exemption declared: documentation/markdown only, no functional behaviour
   (`.agents/rules/test-coverage.md` exception #1), so no tests are required.
2. No protected path modified (`.env`, `CONTEXT.md`, `infra/**`, `data/raw/**` untouched).

Remaining risks / notes:
1. Report is a plan, not an implementation; §5 lists the six next actions (cache module +
   invalidation wiring, two lazy-loads, one useMemo + trivial-memo cleanup, tests).
2. TTLs (30s/15s) and the single-worker in-memory cache assumption depend on the dev
   deployment model; revisit for multi-worker/Redis before production.

# Backend serialization audit + refactor (2026-10-14)

Scope changed:
1. `docs/serialization-audit.md` (new) — full endpoint audit and target contract.
2. `backrooms/services/Supply_directory_API/models.py` — new/changed schemas.
3. `backrooms/services/Supply_directory_API/routes/{suppliers,users,auth,profiles}.py`,
   `main.py` — response_model wiring and slim projections.
4. `backrooms/services/Inventory-API/schemas.py`, `main.py` — `HealthResponse` + typed root.
5. `backrooms/services/APIs/analyzer-api.py` — `IncidentAnalysisResponse` + documented export.
6. `backrooms/services/pyproject.toml` — added `APIs/tests` to pytest `testpaths`.
7. Tests: `Supply_directory_API/tests/test_serialization.py` (new, 11),
   `APIs/tests/test_analyzer_serialization.py` (new, 5);
   updated `test_register.py` (2), `test_users.py` (1), `Inventory-API/tests/test_inventory.py` (1).
8. `uis/backoffice/lib/auth/types.ts`, `uis/backoffice/app/suppliers/page.tsx` — type sync.

What changed (all 28 endpoints; branch `backend-serialization-audit`):
1. Every endpoint now declares an explicit `response_model`. The two `GET /` probes return
   typed `HealthResponse`; the two `DELETE` routes return `MessageResponse`; the analyzer
   `analyze` route returns `IncidentAnalysisResponse`.
2. `POST /suppliers` now takes a dedicated input schema `SupplierCreate` (no client-supplied
   `updated_at`); `Supplier` was split into `SupplierBase` + `SupplierCreate`/`Supplier`, with
   `SupplierRecord`/`SupplierListItem` projections.
3. List endpoints slimmed to consumer fields: `GET /suppliers` → `SupplierListItem` (drops
   `notes`, `updated_at`); `GET /users` → `UserListItem{id,role,is_active}` (drops email/uuid).
4. Sensitive/internal field removal: `POST /users` returns `UserRegistrationResponse{id}`
   (no email/uuid/password); `GET /auth/me` returns `CurrentUserWithProfile`
   (`id,email,role,profile` only); `GET/PUT /users/{id}` return `UserDetail` (no uuid);
   `ProfileResponse` drops the internal `user_id` FK. `email` remains on `GET /auth/me` only.
5. Analyzer response drops internal `score_counts`; the CSV export is documented as a
   `response_model` exception with `response_class`/`responses` metadata.
6. Inventory-API was already correctly serialized (dedicated create/read schemas + flat
   `OrderRead`); only its root probe needed a model. `user_uuid` stays on order responses
   because the orders UI renders it (documented decision).

Validation performed:
1. `uv run pytest` from `backrooms/services` passed 140/140 (was 124; +16 new/updated across
   the serializer contract suites and the analyzer suite). Py-compile and import smoke passed
   for all three apps.
2. Response schemas confirmed against generated OpenAPI for all three apps (list endpoints
   return arrays of the slim item schemas; `/` → `HealthResponse`; export → `text/csv`).
3. `npm run lint` and `npm run build` in `uis/backoffice` passed; all 16 routes generated.
4. No protected path modified (`.env`, `CONTEXT.md`, `infra/**` untouched). Tests run against
   isolated temp TinyDB and in-memory SQLite.

Remaining risks / notes:
1. `GET /users` and `GET /users/{id}` have no current UI consumer; their schemas are shaped for
   admin use and tests. Revisit if an admin screen is added.
2. `POST /users` no longer echoes `email`; this is an intentional API-contract change per the
   audit. The backoffice `register()` already discarded the body and logs in next, so no
   frontend change was needed.
3. The analyzer `results/export` route intentionally has no `response_model` (CSV stream);
   documented in the audit and covered by a test.
4. Inventory order responses still expose `user_uuid`/`asset_id`; kept because the orders UI
   displays the UUID and the flat projection is deliberate. Confirm before removing.

# Frontend performance refactor — website + backoffice (2026-10-13)

Scope changed:
1. `uis/website/app/page.tsx`, `app/application/page.tsx`, `app/globals.css`.
2. `uis/website/components/SiteHeader.tsx` (new), `components/SiteFooter.tsx` (new); removed
   `components/Header.tsx`.
3. `uis/website/hooks/useApplicationForm.ts` (new), `lib/applicationValidation.ts` (new),
   `lib/__tests__/applicationValidation.test.ts` (new).
4. `uis/website/public/robots.txt`, `public/sitemap.xml` (new).
5. `uis/backoffice/components/auth/AuthGuard.tsx`, `app/globals.css`.
6. `uis/backoffice/components/auth/AuthCard.tsx` (new), `hooks/useAuthSubmit.ts` (new).
7. `uis/backoffice/lib/api/errors.ts` (new), `lib/api/__tests__/errors.test.ts` (new);
   `lib/auth/session.ts`, `lib/inventory.ts`, `app/suppliers/page.tsx` now import the shared
   helper.
8. `uis/backoffice/app/{login,register,forgot-password,reset-password,account/change-password}/page.tsx`.
9. `jest.config.js` (added `uis/website` to `roots`), `uis/backoffice/lib/__tests__/inventory.test.ts`
   (import moved to the shared module).
10. `memory-bank/techContext.md`, `memory-bank/progress.md`.

What changed (performance, audit §4):
1. Website hero (audit §4.3): replaced the inline `background-image` of the 2.7 MB `bphoto1.png`
   with `next/image` (`fill`, `preload`, `fetchPriority="high"`, `sizes="100vw"`,
   `object-cover`). Next 16 deprecates `priority` in favour of `preload`, verified in
   `node_modules/next/dist/docs`. The `.hero-motion` keyframes were repointed from
   `background-position` to `object-position` so the pan animation is preserved; reduced-motion
   still disables it.
2. Service/why images (audit §4.4): added per-breakpoint `sizes` so mobile no longer requests
   `w=1920` for a 339 px slot.
3. Backoffice render gating (audit §4.2): `AuthGuard` no longer replaces the route with a
   full-screen "Checking session..." placeholder. It renders `children` immediately (so the LCP
   text paints pre-hydration) and keeps the redirect plus a non-blocking status pill.
4. Contrast (audit §4.6): website white-on-`rose-500` CTAs/modal buttons moved to `rose-600`
   (~4.70:1, AA); backoffice `.nav-icon` `#6f8889` → `#7f9a9b` (~5.2:1 on `#14262e`, AA at 10 px).
5. SEO (audit §4.8): added `public/robots.txt` (with sitemap reference) and `public/sitemap.xml`.

What changed (refactors, audit §5 — all five):
1. §5.1 `parseApiError` de-duplicated into `lib/api/errors.ts`; the three copies (auth session,
   inventory lib, suppliers page) now import it. Existing test coverage moved with the module.
2. §5.2 `SiteFooter` extracted from the two website pages.
3. §5.3 `SiteHeader` extracted with a `linkMode: "anchor" | "route"` prop replacing both the
   anchor-only `Header.tsx` and the route-prefixed inline header on the application page.
4. §5.4 `AuthCard` (+ `AuthAlert`, shared `AUTH_INPUT_CLASS`/`AUTH_SUBMIT_CLASS`) and
   `useAuthSubmit` extracted across the five backoffice auth pages, preserving per-page copy,
   field errors, redirects, and the forgot-password "generic error only" behaviour.
5. §5.5 `useApplicationForm` hook extracted over the pure `validateField`/`validateAll` module;
   the application page is now mostly JSX.

Out of scope (dev-build artefacts, per audit §4.1/§4.5/§4.7): the unminified dev bundle,
`webpack.js`, source maps, and render-blocking CSS. Per the developer's instruction the served
build stays on `next dev`, so these cannot be addressed and are documented rather than "fixed".

Validation performed:
1. `npx jest` from the repo root passed 37/37 across 6 suites (existing 28 + 9 new across the
   shared `parseApiError` and website validation modules).
2. `npm run lint` and `npm run build` passed in `uis/website` (routes `/` and `/application`) and
   `uis/backoffice` (all 14 routes generated).
3. Two pre-existing validation quirks were confirmed and preserved (not fixed) while writing
   tests: the phone regex rejects space-separated digit groups, and an empty `experience` field
   passes because `Number("") === 0`.
4. No live browser/API run was performed (dev servers were not running in this session); the
   changes were validated via typecheck, lint, build, and unit tests only.

Remaining risks / notes:
1. The `performance-audit/before/*` numbers are from `next dev`; the post-refactor Lighthouse
   run also used the dev build, so the comparison is like-for-like. `performance-audit/after/REPORT.md`
   now records the results: Performance rose website 72→83 / 53→66 and backoffice 60→80 / 46→69
   (desktop/mobile), website Accessibility 96→100 and SEO 92→100. Backoffice Accessibility stayed
   95: the cited `.nav-icon` failure was fixed (5 nodes removed) but ~50 other sub-AA dashboard
   tokens remain. Website bytes fell 6,369 → ~3,600 KiB via the hero `next/image`; backoffice LCP
   fell 3.6→0.6 s / 20.1→2.7 s at unchanged bytes via the removed render gate. Dev-bundle TBT/TTI
   are unchanged and remain the reason scores stay below 90.
2. `AuthGuard` now renders protected route content optimistically (one tick before the token
   check resolves). The backoffice overview data is non-sensitive sample data, matching the
   audit's recommended trade-off; if protected data becomes sensitive, revisit this.
3. `memory-bank/projectbrief.md` remains stale (still describes `uis/landing_page` +
   `uis/talent-pipeline-tracker`); `techContext.md` was updated to reflect the current
   website/backoffice stack.
4. The website source images (`bphoto1.png`, `bphoto5.jpg`) remain large on disk; only the
   delivered bytes are optimised by `next/image`.

# Monorepo Docker containerization for development (2026-10-09)

Scope changed:
1. `docker-compose.yml` (root, new) — `ui`, `suppliers-api`, `inventory-api` on an explicit `nexova-net`.
2. `.env` (root, new, gitignored, developer-approved protected path) + `.env.example` (root, new).
3. `uis/Dockerfile`, `uis/.dockerignore`, `uis/start.sh` (new).
4. `backrooms/services/Dockerfile`, `backrooms/services/.dockerignore` (new).
5. `backrooms/services/requirements.txt` (new, generated by `uv export`).
6. `memory-bank/progress.md`.

What changed:
1. UI image `node:22-alpine` installs `uis/website` and `uis/backoffice` deps separately (`npm ci`) and runs both via `start.sh` on 3000 (website) and 3001 (backoffice). Covered by `.dockerignore` (`node_modules`, `.next`, `.env*`, `*.log`). Compose bind-mounts `./uis:/app/uis` plus a read-only `./scripts:/app/scripts` (the backoffice overview imports the repo-root `../../../scripts/src/sample-usage`, which lies outside the `./uis` build context; Turbopack/webpack root is `/app`). Anonymous volumes mask host `node_modules` from the container's.
2. Backend image `python:3.13-slim` installs `uv` (official image) and runs `uv pip install --system -r requirements.txt`. `requirements.txt` was generated from the existing lock with `uv export --frozen --no-dev --no-emit-project --no-hashes --format requirements-txt` (lockfiles untouched, per the ticket wording). Covered by `.dockerignore` (`__pycache__`, `*.pyc`, `.env*`, `tests/`, `*.log`, `.venv`, caches).
3. Two sibling Compose services share that image: `suppliers-api` (Supply_directory_API, 8000, `--reload`, default CMD) and `inventory-api` (Inventory-API, 8001, `--reload`, Compose `command` override). Both bind-mount `./backrooms/services`.
4. All configuration comes from the root `.env` (`env_file` for the APIs; `${...}` interpolation for the UI's `NEXT_PUBLIC_*` values), so nothing is hardcoded in YAML/Dockerfiles. `NEXT_PUBLIC_*` stay `http://localhost:8000/8001` because the browser runs on the host, outside the Docker network.
5. Dev servers run as `next dev --webpack` rather than the Next 16 Turbopack default: Turbopack did not detect host file edits over the Docker Desktop Windows/OneDrive bind mount. Webpack honours `WATCHPACK_POLLING`/`CHOKIDAR_USEPOLLING`, and Uvicorn uses `WATCHFILES_FORCE_POLLING`.

Validation performed:
1. Exemption: containerization is configuration/infrastructure with no application logic, so no unit tests are required (`.agents/rules/test-coverage.md` documented exception #3).
2. `docker compose config -q` passed; root `.env` interpolated into the UI service and confirmed gitignored.
3. `docker compose build` succeeded for all three images (first attempt hit a transient registry EOF pulling `node:22-alpine`; a retry succeeded).
4. `docker compose up -d` started all three containers; health: `GET :8000/` = `{"status":"ok","service":"supplier-directory"}`, `GET :8001/openapi.json` = 200 (Inventory lifespan `create_all` reached Supabase), website `:3000` = 200, backoffice `:3001` = 200.
5. Bind mounts verified host→container for both `uis` and `backrooms/services` via marker files.
6. Service-name DNS verified: the `ui` container resolved `suppliers-api` (172.19.0.2) and `inventory-api` (172.19.0.3); `suppliers-api`→`inventory-api` and `inventory-api`→`suppliers-api` both returned HTTP 200 by service name.
7. Hot reload verified: Uvicorn logged `WatchFiles detected changes ... Reloading` after a host edit to `main.py`; Next/webpack served a host-side existing-file edit and a newly added route file (probe reverted, temp route removed — `git diff` clean).
8. No secrets present in `docker-compose.yml` or either `Dockerfile` (grep). Lockfiles untouched; the tracked recompiled `__pycache__/main.cpython-313.pyc` was restored.

Remaining risks / notes:
1. The ticket's "service name, not localhost" criterion is verified at the network layer but not exercised by app code: every frontend fetch is client-side, so the host browser must use the published `localhost` ports. Documented in `.env.example`.
2. Webpack dev (not Turbopack) is required for reliable watching over Windows/OneDrive bind mounts; polling adds some overhead and Turbopack's `turbopack.root` config is inert in this mode (`experimental.externalDir` covers the cross-directory import instead).
3. The UI image itself does not contain `/app/scripts` (outside the `./uis` build context); the running UI depends on the compose `./scripts` bind mount. Building the image standalone would miss that import.
4. `inventory-api` requires a reachable `DATABASE_URL` at startup; if Supabase is unavailable only that service fails, while `suppliers-api` stays up.
5. Docker Desktop had to be started manually before the daemon was available in this session.

# Backoffice shell CSS cleanup (2026-10-08)

Scope changed:
1. `uis/backoffice/app/globals.css`
2. `memory-bank/progress.md`.

What changed:
1. Removed the now-dead supplier and incident shell rules that the shared `BackofficeShell` (`.bo-*`) replaced: `.supplier-nav`/`.supplier-brand*`/`.supplier-nav-link*`/`.supplier-connected`/`.supplier-main`/`.supplier-header*`/`.supplier-content` and the equivalent `.incident-*` shell rules, along with their responsive overrides.
2. Trimmed `.supplier-page`/`.incident-page` to only their CSS custom properties (the `.bo-shell` now owns layout, background, and typography). Repointed the incident footer rule from `.incident-main footer` to `.incident-page footer`.
3. Kept all content-specific rules (heroes, tables, forms, filters, badges, and the inventory views).

Validation performed:
1. Exemption: CSS-only presentation change with no functional behaviour (per `.agents/rules/test-coverage.md`), so no new tests are required.
2. `npm run lint` in `uis/backoffice` passed.
3. `npm run build` in `uis/backoffice` passed; all routes generated (supplier, incident, and the four inventory views).

Remaining risks / notes:
1. None functional. The supplier/incident views depend on the `--supplier-*`/`--incident-*` variables inherited from their page root class; removing those page classes would break the theme.

# Backoffice inventory order labels (2026-10-08)

Scope changed:
1. `uis/backoffice/app/inventory/products/page.tsx`
2. `uis/backoffice/app/inventory/orders/page.tsx`
3. `uis/backoffice/app/inventory/orders/inbound/page.tsx`
4. `uis/backoffice/app/inventory/orders/outbound/page.tsx`
5. `memory-bank/progress.md`.

What changed:
1. Renamed the user-facing inventory vocabulary from "asset entry"/"asset exit" to "inbound order"/"outbound order" across the four views: page titles, hero copy, action links/buttons, card headings, success/error messages, the order-history type badges, the empty state, and the loading fallbacks.
2. Left the API/domain identifiers untouched (`exit_type`/`Exit type`, the `inbound`/`outbound` kind values, and the routes). No data or behavior change.

Validation performed:
1. Exemption: this is a copy-only change with no functional behaviour (per `.agents/rules/test-coverage.md`), so no new tests are required.
2. `npm run lint` in `uis/backoffice` passed.
3. `npm run build` in `uis/backoffice` passed; all four `/inventory/*` routes generated.

Remaining risks / notes:
1. The CONTEXT document names the entities `AssetEntry`/`AssetExit`; the UI now uses the inbound/outbound order vocabulary requested by the developer. The underlying entity/route names are unchanged.

# Supply Directory API launch path fix (2026-10-08)

Scope changed:
1. `backrooms/services/Supply_directory_API/main.py` — added a `sys.path` bootstrap that puts `backrooms/` on the path before the absolute `services.*` imports.
2. `memory-bank/progress.md`.

What changed:
1. `main.py` and every internal module import via `services.Supply_directory_API.*`, which requires the `backrooms/` directory on `sys.path`. Launching `uvicorn main:app` from inside `Supply_directory_API/` (or any cwd that is not `backrooms/`) raised `ModuleNotFoundError: No module named 'services'` because only the service folder was importable.
2. Added a bootstrap mirroring `Inventory-API/main.py`: `BACKROOMS_ROOT = Path(__file__).resolve().parent.parent.parent` is inserted into `sys.path` before the `services.*` imports. This lets the app be launched directly with `python -m uvicorn main:app` from the service folder while preserving the `services.Supply_directory_API.main` import path used by pytest. No behavior change.

Validation performed:
1. `uv run python -m py_compile Supply_directory_API/main.py` passed.
2. Import smoke from `backrooms/`: `from services.Supply_directory_API.main import app` printed `Nexova Supplier Directory API`.
3. Top-level launch import from the service folder: `python -c "import main"` (outer venv) printed `Nexova Supplier Directory API`.
4. Live server on port 8123: `GET /` returned `{"status":"ok","service":"supplier-directory"}` and `/openapi.json` listed every route (`/auth/*`, `/users*`, `/profiles/me`, `/suppliers*`).
5. `uv run pytest` passed 124/124.

Remaining risks / notes:
1. Recommended launch command uses the project venv that contains uvicorn: from `backrooms/services` run `uv run uvicorn services.Supply_directory_API.main:app --reload --app-dir ..`. The inner `backrooms/services/Supply_directory_API/.venv` exists but lacks `uvicorn`, so `uv run` from inside the service folder picks an incomplete environment — use the shared `backrooms/services` venv.
2. The Supplier Directory API and the Inventory API both default to port 8000; run the Inventory service with `--port 8001` to match the backoffice `NEXT_PUBLIC_INVENTORY_API_URL`.

# Milestone 5 Nexova inventory management UI (2026-10-08)

Scope changed:
1. `uis/backoffice/lib/inventory.ts` (new) — typed integration module for every `/inventory` call.
2. `uis/backoffice/components/backoffice/BackofficeShell.tsx` (new) — shared nav/header/content shell.
3. `uis/backoffice/app/inventory/products/page.tsx`, `app/inventory/orders/page.tsx`, `app/inventory/orders/inbound/page.tsx`, `app/inventory/orders/outbound/page.tsx` (new).
4. `uis/backoffice/app/globals.css` — added `.bo-*` shell styles and `.inventory-*` view styles.
5. `uis/backoffice/app/suppliers/page.tsx`, `app/incidents/page.tsx` — migrated to `BackofficeShell`.
6. `uis/backoffice/app/page.tsx` — added an Inventory link to the overview sidebar.
7. `uis/backoffice/.env.example` — added `NEXT_PUBLIC_INVENTORY_API_URL`.
8. `jest.config.js` (roots now include `uis/backoffice`), `uis/backoffice/tsconfig.json` (exclude `__tests__`).
9. `uis/backoffice/lib/__tests__/inventory.test.ts` (new).
10. `memory-bank/progress.md`.

What changed:
1. `lib/inventory.ts` centralises all API access (no component calls `fetch`). It reuses `authorizedFetch` for the bearer token and 401 redirect, exposes `listAssets`, `listOrders`, `createInboundOrder`, `createOutboundOrder`, a `parseApiError` helper for `detail` string/array payloads, and a pure `stockLevel` helper with documented thresholds (0 = out, 1–9 = low, ≥10 = healthy).
2. Built the four context-mandated views with Nexova domain labels (Asset, asset entry, asset exit, SKU, office): products with colour-coded stock indicators and per-row entry/exit links; inbound form (asset selector by name, success clears + confirms, visible errors); outbound form (reactive available-stock readout, client over-stock warning, inline `400` message near quantity); read-only order history with inbound/outbound distinction, quantity, date, and `user_uuid`.
3. Extracted `BackofficeShell` (brand, numbered nav with `usePathname` active state, connected-status line, page header, content slot) and migrated the supplier and incident pages onto it. The home dashboard keeps its distinct metrics layout and only gained an Inventory link.
4. Route protection is unchanged: the existing global `AuthGuard` already redirects unauthenticated users on all non-public paths, so no per-page guard was added.
5. Added the backoffice to the root Jest `roots` and a happy/edge/failure suite for the integration module (stock thresholds, error parsing, and mocked-fetch happy + `400` failure paths). Used `@jest/globals` imports to stay lint/type-safe; `__tests__` is excluded from the Next build typecheck.

Validation performed:
1. `npx jest` from the repo root passed 28/28 across 4 suites (17 existing tracker tests + 11 new inventory tests).
2. `npm run lint` in `uis/backoffice` passed with no errors or warnings.
3. `npm run build` in `uis/backoffice` passed and generated `/inventory/products`, `/inventory/orders`, `/inventory/orders/inbound`, and `/inventory/orders/outbound` alongside the existing routes.

Remaining risks / notes:
1. The Inventory API is a separate service from the auth/supplier API, so the backoffice needs `NEXT_PUBLIC_INVENTORY_API_URL` (default `http://localhost:8001`). The service's `INVENTORY_ALLOWED_ORIGINS` already allows `localhost:3000/3001`, and the Inventory API shares `JWT_SECRET_KEY` with the Supply Directory auth so the same login token authorises writes.
2. The old `.supplier-nav`/`.incident-nav` shell rules remain in `globals.css` but are now unused (the shell owns that markup); removing them is a low-risk cleanup follow-up.
3. `parseApiError` is now duplicated in `lib/inventory.ts` (also present in `lib/auth/session.ts` and `app/suppliers/page.tsx`); extracting one shared helper remains a candidate.
4. No live API or browser end-to-end run was performed in this session — the pages were validated via typecheck, lint, build, and unit tests only.


# Milestone 5 Nexova inventory API with SQLModel + Supabase (2026-10-07)

Scope changed:
1. `backrooms/services/Inventory-API/` (new) — `main.py`, `database.py`, `models.py`, `schemas.py`, `routers/inventory.py`, `seed.py`, `.env.example`, `tests/`.
2. `backrooms/services/Inventory-API/.env` — replaced the loose `SUPABASE_URL` with the CONTEXT-required `DATABASE_URL` (Transaction pooler URI). Developer approved editing this protected file.
3. `backrooms/services/pyproject.toml` — added `Inventory-API/tests` to pytest `testpaths` and `Inventory-API` to coverage `source`.
4. `backrooms/services/Supply_directory_API/models.py` — added a `uuid` field to `User`/`UserResponse` (inherited by `AuthenticatedUser`).
5. `backrooms/services/Supply_directory_API/auth/services.py` — `get_user_by_id`/`get_user_by_email`/`get_user_entry_by_email` now lazily backfill a UUID for legacy user documents.
6. `testing.md`, `memory-bank/progress.md`.

What changed:
1. Standalone FastAPI service (the folder name has a hyphen, so it runs as an app root rather than an importable package) registering one `APIRouter(prefix="/inventory")` with the six CONTEXT endpoints: list/create/get assets and inbound/outbound/orders.
2. `Asset`, `AssetEntry`, `AssetExit` SQLModel models; `asset_id` is a database-level FK to `assets.id`. `current_stock` is never stored — it is computed with a single grouped aggregate per order table (no N+1) as `SUM(entries) − SUM(exits)`.
3. Separate Pydantic schemas (`schemas.py`); endpoints never return raw ORM objects. `AssetExitCreate` enforces allocation⇒`assigned_to` and consumption⇒null.
4. Outbound orders that would exceed stock are rejected with `HTTP 400` and the exact CONTEXT message before any row is written. Every order stores `current_user.uuid` sourced from TinyDB.
5. Dual DB in one app: it reuses `services.Supply_directory_API.auth.dependencies.get_current_user` (TinyDB) and a per-request SQLModel `Session` via `Depends(get_sql_session)` (Supabase). `SQLModel.metadata.create_all(engine)` runs in the FastAPI lifespan.
6. `database.py` pins `postgresql+psycopg2` because SQLAlchemy 2.1 otherwise resolves a bare `postgresql://` URL to psycopg v3, which is not installed.
7. `seed.py` seeds 6 assets, 5 entries, and 3 exits (idempotent) matching the CONTEXT tables.
8. Reads are public; writes require the TinyDB bearer token, per the milestone rule and the Nexova CONTEXT.

Validation performed:
1. `uv run pytest --cov` from `backrooms/services` passed 124/124 (108 existing + 16 new). Inventory coverage: `routers/inventory.py` 100%, `schemas.py` 100%, `models.py` 100%, `database.py` 90%, `main.py` 92%, `seed.py` 86%; suite total 94%.
2. `uv run python -m py_compile` passed for every new module.
3. Existing authentication suites still pass after the `User.uuid` change.
4. `git diff --check` passed (only benign LF→CRLF notices); recompiled tracked `Supply_directory_API/**/__pycache__/*.pyc` restored; `.env` confirmed gitignored.
5. Live Supabase validation (transaction pooler): `DATABASE_URL` connected, `uv run python seed.py` created the schema and inserted 6 assets / 5 entries / 3 exits, and an end-to-end `TestClient` smoke returned `GET /inventory/products` net stock `NXV-IT-001=12, NXV-PER-001=15, NXV-PER-002=15, NXV-OFF-001=38` with `GET /inventory/orders` = 8, matching the CONTEXT seed math. `inspect(engine)` confirmed `assets`, `asset_entries`, `asset_exits` exist with `asset_entries.asset_id` FK → `assets`.

Remaining risks / notes:
1. RESOLVED — the initial `password authentication failed for user "postgres"` was caused by stray square brackets around the password in `DATABASE_URL` (`[Gannendorf777]`). Stripping them fixed the connection; the corrected value is now in `Inventory-API/.env`.
2. The connected Supabase MCP points at a different project (`lawkjzjxxtxxmsnakazx`) than the one in `.env` (`jrznvxqznekzvwcqwycu`); no MCP DDL was applied to avoid writing to the wrong project.
3. `create_all` is dev-only per the milestone warning; adopt Alembic before production.
4. Tests run on SQLite rather than Postgres; FK/unique semantics are asserted at route level plus the DB constraints created by `create_all`.

# Test-coverage rule for functional changes (2026-10-07)

Scope changed:
1. `.agents/rules/test-coverage.md` (new) — always-active rule requiring happy, edge, and failure tests for every functional code change, with documented exemptions and anti-patterns.
2. `AGENTS.md` — added the rule to the commit workflow (new step 4, steps renumbered) and to the section 5 required rule discovery list.

What changed:
1. Added a monorepo-wide rule mandating that functional code changes (business logic, API routes, utilities, components, data transforms) ship add-or-update automated tests in the same change, each with a happy case, an edge case, and a failure case, asserting business behaviour rather than serialisation. Tests follow existing conventions (pytest in `backrooms/services`, Jest in `uis/talent-pipeline-tracker/__tests__`), and the targeted suite must be run and its result captured before the progress update and commit.
2. Documented exemptions (docs/markdown, CSS/styling, config/static markup with no logic, trivial copy changes) that must be stated in the progress entry when used.
3. Wired the rule into `AGENTS.md` section 2 (step 4, renumbering the later steps) and section 5 (required read list).

Validation performed:
1. Exemption declared: this change is governance-only (markdown docs plus one contract file), adding no functional behaviour, so under the new rule itself no tests are required.
2. `git diff --check` on the changed files (to be run at commit time) — no whitespace errors expected.

Remaining risks / notes:
1. `scripts/` and `uis/landing_page` currently have no test harness. Future functional changes there will trigger the rule and require either a harness or a documented exemption; no harness was added in this pass.
2. The rule is a policy contract, not an automated gate; enforcement relies on agents following `AGENTS.md` and reviewers checking.

# FE-019 frontend utility test suite (2026-09-22)

Scope changed:
1. `jest.config.js` (new, repo root) — ts-jest transform (inline `module: commonjs`, `isolatedModules: true`, `ignoreDeprecations: "6.0"`), node test environment, `roots` scoped to `uis/talent-pipeline-tracker`, `@/*` moduleNameMapper.
2. `uis/talent-pipeline-tracker/__tests__/` (new) — `labels.test.ts`, `storage.test.ts`, `session.test.ts`.
3. `uis/talent-pipeline-tracker/lib/auth/session.ts` — exported the previously private `parseApiError` helper so it can be unit-tested.
4. `package.json` (root) — added a `test` script (`jest --coverage`).
5. `uis/talent-pipeline-tracker/tsconfig.json` — excluded `__tests__` so `next build` does not type-check Jest files.
6. `.gitignore` — added `coverage/`.
7. `testing.md` (repo root) — added the FE-019 section and frontend run instructions.

What changed:
1. Added 17 Jest tests covering three utility functions (each with happy-path + failure-mode): `toStatusLabel`/`toStageLabel` (formatters), `hasValidSession` + token storage round-trip (token helper), and `parseApiError` (response parser). The token helper is exercised against real base64url JWTs in a mocked `window.localStorage` (node environment, no jsdom dependency).

Validation performed:
1. `npx jest --coverage` from the repo root passed 17/17 (3 suites).
2. `npm run build` in `uis/talent-pipeline-tracker` passed after the tsconfig exclusion.
3. Coverage: `lib/labels.ts` 100%, `lib/auth/storage.ts` 88%; the remaining files in the report (`client.ts`, `session.ts`) are pulled in transitively and not part of FE-019 scope.

Remaining risks / notes:
1. ts-jest 29.4.12 is paired with jest 30.5.2 (compatible per peer deps) and TypeScript 6.0.3, which required `ignoreDeprecations: "6.0"` for the deprecated `moduleResolution: node10` used by the CommonJS transform.
2. No `jest-environment-jsdom` is installed; the storage tests use a minimal in-memory `window`/`localStorage` stand-in, which is sufficient for the token helper logic but would not exercise real browser storage quirks.

# API-042 backoffice endpoint test suite (2026-09-22)

Scope changed:
1. `backrooms/services/Supply_directory_API/tests/test_suppliers.py` (new) — three-tier coverage of the `/suppliers` directory CRUD.
2. `backrooms/services/Supply_directory_API/tests/test_users.py` (new) — user management endpoints (`GET /users`, `GET/PUT/DELETE /users/{id}`) with ownership/admin authorization.
3. `backrooms/services/conftest.py` — added `admin_user`/`admin_headers` and `manager_user`/`manager_headers` fixtures (register then promote via the service layer).
4. `backrooms/services/pyproject.toml` — broadened `[tool.coverage.run] source` to include `routes/suppliers.py` and `routes/users.py`.
5. `testing.md` (repo root) — added the API-042 test plan, updated the combined coverage results, and documented the authorization-ordering finding.

What changed:
1. Added 35 backoffice tests: 21 for `/suppliers` and 14 for `/users`. Each endpoint has happy-path, edge-case, and failure-mode coverage asserting business decisions (currency/country matching, category requirements, rate-update `updated_at` refresh, non-writer `403`, ownership rules, admin-only role changes).
2. Coverage is now a single combined report across the authentication and backoffice modules via `uv run pytest --cov`.

Validation performed:
1. `uv run pytest` from `backrooms/services` passed 108/108.
2. `uv run pytest --cov` reported 90% total: `routes/suppliers.py` 98%, `routes/users.py` 98%, auth modules unchanged (auth 86–95%). Both backoffice groups exceed API-042's 60% target and auth remains above AUTH-088's 70%.
3. Confirmed the tracked `suppliers_db.json` is unmodified.

Remaining risks / notes:
1. A non-admin requesting a non-existent user id returns `403` (not `404`) because `_require_owner_or_admin` runs before the record lookup — a deliberate decision that hides record existence. The unknown-id tests therefore exercise the admin path.
2. `auth/email.py` remains at 43% by design (Resend provider call stubbed in tests).

# AUTH-088 authentication unit test suite (2026-09-22)

Scope changed:
1. `backrooms/services/conftest.py` (new) — pytest bootstrap (adds `backrooms/` to `sys.path`, sets auth env vars before import, temp-TinyDB + client + auth-header + email-stub fixtures).
2. `backrooms/services/Supply_directory_API/tests/` — eight new pytest modules: `test_security.py`, `test_register.py`, `test_login.py`, `test_me.py`, `test_forgot_password.py`, `test_reset_password.py`, `test_change_password.py`, `test_services.py`.
3. `backrooms/services/pyproject.toml` — added `[tool.pytest.ini_options]` (`testpaths`) and `[tool.coverage.run]` (`source` scoped to `auth/` + `routes/auth.py`).
4. `testing.md` (repo root) — test plan, run instructions, coverage results, and AI-assisted-workflow notes.
5. `.gitignore` — added `.coverage` and `.pytest_cache/`.

What changed:
1. Wrote 73 pytest tests covering every authentication endpoint (`POST /users`, `POST /auth/login`, `GET /auth/me`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `POST /auth/change-password`) plus the token/password primitives in `auth/security.py` and the auth service layer in `auth/services.py`.
2. Each endpoint has happy-path, edge-case, and failure-mode coverage, asserting business decisions (bcrypt storage, role defaulting, enumeration resistance, single-use/expiry reset tokens, inactive-account rejection, wrong-current-password rejection) rather than response serialisation.
3. Coverage is scoped to the authentication module via `[tool.coverage.run] source` so a bare `uv run pytest --cov` reports auth-only numbers instead of the whole package.

Validation performed:
1. `uv run pytest` from `backrooms/services` passed 73/73.
2. `uv run pytest --cov` reported 87% across the authentication module (312 statements): security 93%, services 95%, dependencies 94%, routes/auth 86%, email 43% (provider call intentionally stubbed).
3. Confirmed the tracked `suppliers_db.json` is unmodified and `password_resets_db.json` is not created in the repo (tests use a temp TinyDB).

Remaining risks / notes:
1. `auth/email.py` sits at 43% because `send_password_reset_email` (the Resend HTTP call) is stubbed in endpoint tests; only the deterministic helpers (`is_email_delivery_configured`, `build_password_reset_url`) are covered. Acceptable for a unit suite — the provider boundary is not meaningful to exercise here.
2. The pre-existing standalone script `tests/test_password_recovery.py` is retained unchanged; it is not collected by pytest (no `test_*` functions) but still exercises the full reset flow when run directly.
3. Tracking of the pre-existing `__pycache__/*.pyc` files: test runs recompile them (diff noise). They are restored after validation, consistent with prior sessions; fully untracking them remains a separate cleanup needing approval.

# Error handling LOW-severity remediation (2026-09-21)

Scope changed:
1. `backrooms/services/APIs/analyzer-api.py`
2. `backrooms/services/Supply_directory_API/auth/services.py`
3. `backrooms/services/Supply_directory_API/routes/{auth,profiles,suppliers}.py`
4. `scripts/src/sample-usage.ts`
5. `uis/backoffice/app/page.tsx`, `app/incidents/page.tsx`, `app/suppliers/page.tsx`, `app/account/profile/page.tsx`
6. `uis/talent-pipeline-tracker/lib/api/notes.ts`, `app/page.tsx`, `app/candidates/[id]/page.tsx`, `app/candidates/[id]/edit/page.tsx`

What changed:
1. LOW-1 (`analyzer-api.py`): upload read now happens inside `try/except` (client disconnect/IO → clean `400`) and enforces a 10 MB limit via `file.read(MAX_UPLOAD_BYTES + 1)` → `413` for oversized files.
2. LOW-2 (`auth/email.py`): already resolved in the HIGH pass (SDK send wrapped in `EmailDeliveryError`); no change needed.
3. LOW-3 (`auth/services.py`): the compensating rollback in `create_user` now catches `(OSError, ValueError)` instead of the broad `except Exception`, so only file-I/O/validation failures trigger cleanup.
4. LOW-4 (`routes/profiles.py`): `update_profile`'s "Profile disappeared while updating" `RuntimeError` is caught at the route and mapped to a logged `500` with a generic message.
5. LOW-5 (`routes/suppliers.py`): added `_get_after_write` helper that re-reads a row after `insert`/`update` and raises a logged `500` (instead of an unhandled `TypeError`) when the row is unexpectedly missing; used by create, rate-update, and status-update.
6. LOW-6 (`routes/auth.py`): login now catches `ValueError` from `verify_password` (corrupt/malformed stored hash), logs the data-integrity issue, and returns `401` instead of a `500`.
7. LOW-7: added "Try again" buttons that re-invoke the load function on load-error states in the backoffice profile and suppliers pages, and the tracker list, candidate detail (candidate + notes), and edit pages. Loaders were extracted into `useCallback` so the retry button and effect share the same function; files gained the `/* eslint-disable react-hooks/set-state-in-effect */` directive (matching the existing suppliers page convention).
8. LOW-8 (`lib/auth/storage.ts`): no action — the silent `localStorage` catches are documented and deliberate.
9. LOW-9 (`lib/api/notes.ts`): `normalizeNotes` now throws `"Received an unexpected notes response."` instead of returning `[]`, so a malformed payload surfaces the existing notes error state rather than a false "No internal notes yet."
10. LOW-10 (`app/incidents/page.tsx`): the "Download results ↓" link is only rendered after a local analysis completes (`{analysis ? <a …> : null}`), removing the fresh-load `404`/raw-JSON path.
11. LOW-11 (`scripts/src/sample-usage.ts` + `uis/backoffice/app/page.tsx`): `sampleUsageResults` is computed inside a `try/catch` (returns `null` on failure and logs to console), and the backoffice overview guards against `null` with a friendly error panel instead of crashing the whole dashboard.

Validation performed:
1. `uv run python -m py_compile` passed for `auth/services.py`, `routes/{auth,profiles,suppliers}.py`, and `APIs/analyzer-api.py`.
2. `uv run --with httpx2 python Supply_directory_API/tests/test_password_recovery.py` passed 19/19 (unchanged).
3. `npm run lint` and `npm run build` passed in both `uis/backoffice` and `uis/talent-pipeline-tracker`.
4. `git diff --check` passed (only benign LF→CRLF notices); recompiled tracked `__pycache__/*.pyc` files restored.

Remaining risks / notes:
1. LOW-1 adds a 10 MB upload cap (returning `413`); the incidents frontend does not yet special-case `413`, so it renders the generic analyzer error text. Acceptable for this pass.
2. The React Compiler lint rule (`react-hooks/set-state-in-effect`) required the same file-level disable directive already used by `suppliers/page.tsx`; the data-fetching pattern itself is unchanged from the original code.
3. The audit's "Observations outside the 8 categories" (shared `_last_metrics` across users, unauthenticated export, un-debounced search) remain open for a separate pass.

# Error handling MEDIUM-severity remediation (2026-09-21)

Scope changed:
1. `backrooms/services/Supply_directory_API/auth/security.py`
2. `backrooms/services/Supply_directory_API/routes/auth.py`
3. `scripts/CSV_analyzer/analyze.py`
4. `uis/backoffice/lib/auth/client.ts`, `uis/backoffice/lib/auth/session.ts`
5. `uis/talent-pipeline-tracker/lib/auth/client.ts`, `uis/talent-pipeline-tracker/lib/auth/session.ts`

What changed (MED-1 — unguarded JWT env parsing):
1. `auth/security.py` now parses and validates `JWT_EXPIRY_MINUTES` and `PASSWORD_RESET_EXPIRY_MINUTES` once at import via a `_read_int_env` helper that raises a clear `RuntimeError` (e.g. "JWT_EXPIRY_MINUTES must be an integer, got 'abc'"; "PASSWORD_RESET_EXPIRY_MINUTES must be at least 15, got 5") instead of a raw `ValueError`/`RuntimeError` mid-request.
2. `token_expiry_minutes()` and `password_reset_expiry_minutes()` now return the precomputed, validated constants, so no per-request parse/validation can 500 the login or reset flows.
3. `routes/auth.py` wraps the `create_password_reset` call in `try/except (RuntimeError, ValueError)` mapping to `503` with alerting, so a config problem after the user lookup no longer surfaces as a 500 the UI used to swallow.

What changed (MED-2 — raw network errors shown to users):
1. `authorizedFetch` in both `lib/auth/client.ts` files and a new `request` helper in both `lib/auth/session.ts` files wrap `fetch` in `try/catch` and rethrow a friendly "Network error — unable to reach the server. Please check your connection and try again." instead of the browser's raw `TypeError: Failed to fetch`/DNS message. Parsed API `detail` is still preserved for non-2xx responses. All four unauthenticated calls (login, register, forgot-password, reset-password) now go through `request`; authorized calls (me, profile, change-password) are covered by `authorizedFetch`.

What changed (MED-3 — CSV analyzer CLI traceback):
1. `scripts/CSV_analyzer/analyze.py` catches `EOFError` around `input()` (closed stdin/CI/automation) and skips the export prompt, and wraps `export_results` in `try/except OSError` writing a message to stderr and returning exit code 1 (the analysis itself already succeeded).

What changed (MED-4 — PII/token leak into logs):
1. Already resolved in the HIGH pass: the reset send failure is logged with a sanitized `logger.error("... failed for an active account")` and no exception object/recipient/URL/token. Verified no `logger.exception` remains in the Supply Directory service.

Validation performed:
1. `uv run python -m py_compile` passed for `auth/security.py` and `routes/auth.py`.
2. `uv run --with httpx2 python Supply_directory_API/tests/test_password_recovery.py` passed 19/19.
3. Fail-fast checks confirmed clear `RuntimeError` messages for non-numeric `JWT_EXPIRY_MINUTES` and out-of-range `PASSWORD_RESET_EXPIRY_MINUTES`.
4. `python -m py_compile analyze.py` passed; `python analyze.py incidents-nexova.csv < /dev/null` exited `0` with no traceback (EOFError handled).
5. `npm run lint` and `npm run build` passed in both `uis/backoffice` and `uis/talent-pipeline-tracker`.
6. `git diff --check` passed (only benign LF→CRLF notices); recompiled tracked `__pycache__/*.pyc` files restored.

Remaining risks / notes:
1. MED-1 validates config at import; a deliberately malformed `JWT_EXPIRY_MINUTES`/`PASSWORD_RESET_EXPIRY_MINUTES` now fails the whole service at startup with a clear message rather than returning 500s per request — the intended fail-fast behavior.
2. The friendly network-error wrapper was applied to the auth layer only. The tracker candidate client (`lib/api/client.ts`) still lets a raw `TypeError` propagate from `fetch`; wrapping it is a candidate follow-up (noted in the audit's broader network-error theme but outside the listed MEDIUM items).
3. Remaining LOW-severity findings (upload size limit, retry CTAs, notes parse fallback, export download handling, sample-usage error boundary) are intentionally deferred.

# Error handling HIGH-severity remediation (2026-09-20)

Scope changed:
1. `backrooms/services/Supply_directory_API/auth/email.py`
2. `backrooms/services/Supply_directory_API/routes/auth.py`
3. `backrooms/services/Supply_directory_API/tests/test_password_recovery.py`
4. `backrooms/services/APIs/analyzer-api.py`
5. `uis/backoffice/app/forgot-password/page.tsx`
6. `uis/talent-pipeline-tracker/app/forgot-password/page.tsx`
7. `uis/talent-pipeline-tracker/lib/api/client.ts`

What changed (HIGH-1 — silent password-reset failures):
1. `auth/email.py` now exposes typed `EmailConfigurationError` and `EmailDeliveryError`, plus `is_email_delivery_configured()`.
2. `send_password_reset_email` raises `EmailConfigurationError` for a missing `RESEND_API_KEY` and wraps provider failures in `EmailDeliveryError` instead of leaking the raw SDK exception.
3. `routes/auth.py` checks `is_email_delivery_configured()` **before** the user lookup, so a misconfigured service returns `503` for every address (no enumeration) instead of silently returning `200`.
4. The broad `except Exception` around the send is gone. `EmailConfigurationError` maps to `503`; `EmailDeliveryError` is logged with a sanitized message (no recipient, reset URL, or token) while still returning the generic `200` so delivery failures cannot be used to enumerate registered accounts. This also removes the PII/token traceback leak flagged as MED-4.
5. Both forgot-password pages now set the confirmation only on a resolved (2xx) request and show a neutral "Something went wrong — please try again." on network or server failure, so users are no longer told an email was sent when the request failed.

What changed (HIGH-2 — raw API bodies rendered in the tracker UI):
1. `uis/talent-pipeline-tracker/lib/api/client.ts` parses FastAPI `detail` (string or validation array) into a friendly message, falls back to `Request failed with status <code>` for non-JSON/HTML bodies, and logs the raw body to the console instead of throwing it into React error state.

What changed (HIGH-3 — raw exception/temp-path in analyzer detail):
1. `backrooms/services/APIs/analyzer-api.py` logs the real exception with `logger.exception` server-side and returns the fixed client-safe `400` detail "The uploaded file is not a valid CSV.", removing the interpolated `OSError` temp-file path.

Validation performed:
1. `uv run python -m py_compile` passed for `routes/auth.py`, `auth/email.py`, and `APIs/analyzer-api.py`.
2. `uv run --with httpx2 python Supply_directory_API/tests/test_password_recovery.py` passed 19/19 checks (unknown-address `200`, known-address send, expiry, single-use, malformed/expired/type-confusion `400`, change-password, bcrypt storage). The test now sets a dummy `RESEND_API_KEY` to satisfy the new configuration pre-check while still stubbing the sender.
3. `npm run lint` and `npm run build` passed in `uis/talent-pipeline-tracker`; `npm run lint` and `npm run build` passed in `uis/backoffice`.
4. `git diff --check` passed (only benign LF→CRLF notices); the inadvertently recompiled tracked `__pycache__/auth.cpython-313.pyc` was restored.

Remaining risks / notes:
1. Per the audit's stated tradeoff, a genuine provider send failure still returns `200` to avoid account enumeration; the alerting hook is the sanitized `logger.error`, so a delivery outage is visible in logs rather than to the user.
2. MED-1 (unguarded env parsing at startup / per request) and MED-2 (raw network errors in `lib/auth/session.ts`) remain open; they were intentionally out of scope for the HIGH-only pass.
3. `parseApiError` is now duplicated between `lib/api/client.ts` and `lib/auth/session.ts`; extracting a shared helper is a candidate for the MEDIUM hardening sprint.

# Error handling audit (2026-09-19)

Scope audited:
1. `backrooms` — analyzer FastAPI + Supply Directory API (routes, auth, services, email, security, database, tests)
2. `scripts` — CSV analyzer CLI + TypeScript business logic module
3. `UIs` — backoffice, talent-pipeline-tracker, website, landing page (82 source files total; build artifacts and virtualenvs excluded)

What changed: no code changes — audit-only pass. Full findings saved to root `error-handling-audit-report.md`.

Summary of findings (by severity):
1. No CRITICAL findings.
2. HIGH (3): password-reset email failures swallowed end-to-end so users are told an email was sent when none was (`routes/auth.py` + both forgot-password pages); tracker API client throws raw response bodies into UI error states (`lib/api/client.ts`); analyzer API returns raw exception text with temp-file paths in 400 details (`analyzer-api.py`).
3. MEDIUM (4): unguarded env parsing in `auth/security.py` (startup crash / 500 / swallowed reset misconfiguration); raw browser network errors shown via `lib/auth/session.ts`; CLI analyzer unguarded export/`input()` (EOFError under automation); potential PII + reset token in logs via `logger.exception` in `routes/auth.py`.
4. LOW (11): unguarded upload read, email SDK call, broad rollback except, profile invariant error, supplier route DB errors, malformed-hash login 500, missing retry CTAs on load errors, documented localStorage swallows, notes normalize-to-`[]` fallback, export download link, import-time `runSampleUsage()` with no error boundary.
5. Exit codes (category 8): no violations — `analyze.py` and the password-recovery test script return distinct codes.

Recommended next steps:
1. Fix HIGH-1 (reset email) first: distinguish config errors (503 + alerting) from send failures; the UI should show the generic confirmation only after a real 200.
2. Fix HIGH-2/HIGH-3: stop rendering raw server/exception text in the UI; parse `detail` like the backoffice `parseApiError`; return fixed messages server-side.
3. Then the MEDIUM items plus retry CTAs (LOW-7) in a follow-up hardening sprint.

# Sprint 3 Password recovery, change, and release readiness (2026-09-16)

Scope changed:
1. `backrooms/services/Supply_directory_API/models.py`
2. `backrooms/services/Supply_directory_API/database.py`
3. `backrooms/services/Supply_directory_API/auth/security.py`
4. `backrooms/services/Supply_directory_API/auth/services.py`
5. `backrooms/services/Supply_directory_API/auth/email.py` (new)
6. `backrooms/services/Supply_directory_API/routes/auth.py`
7. `backrooms/services/Supply_directory_API/tests/test_password_recovery.py` (new) + `tests/__init__.py`
8. `backrooms/services/Supply_directory_API/.env.example`, `backrooms/services/pyproject.toml`, `backrooms/services/uv.lock`
9. `uis/backoffice/lib/auth/{types,session}.ts`, `app/{login,forgot-password,reset-password,account/change-password}/page.tsx`, `components/auth/{AuthGuard,AccountBar}.tsx`
10. `uis/talent-pipeline-tracker/lib/auth/{types,session}.ts`, `app/{login,forgot-password,reset-password,account/change-password}/page.tsx`, `components/auth/{AuthGuard,AccountBar}.tsx`
11. Root `.gitignore`

What changed:
1. Added `POST /auth/forgot-password`. It always returns `200` with a generic message whether or not the address is registered, so it cannot be used to enumerate accounts. A reset email is only generated for existing active users.
2. Added `POST /auth/reset-password`. It decodes a dedicated reset JWT (`type="password_reset"`, `sub`, `exp`, `jti`), verifies the persisted TokenState is unused and unexpired, marks it used, and only then writes the new bcrypt hash. Invalid, expired, malformed, wrong-type, and already-used tokens all return `400`.
3. Added `POST /auth/change-password`. It requires a bearer session and returns `400` when the current password is wrong, otherwise stores a new bcrypt hash.
4. Introduced a separate TinyDB file for reset-token state (`password_resets_db.json`) so the tracked `suppliers_db.json` seed data is never dirtied at runtime. The file is gitignored.
5. Reset-token expiry is configurable through `PASSWORD_RESET_EXPIRY_MINUTES` and validated to the required 15-60 minute window.
6. Integrated Resend through `auth/email.py` using env-only credentials (`RESEND_API_KEY`, `RESEND_FROM_EMAIL`). The message includes a styled, mobile-readable HTML body plus a plain-text fallback and the reset link built from `PASSWORD_RESET_URL`.
7. Added the three frontend routes to both internal apps with per-app wording: `/forgot-password` (disables the form after submission and shows the generic confirmation), `/reset-password` (reads `?token=`, validates matching passwords, redirects to `/login?reset=success`, and shows an error plus a link back to forgot-password on failure), and `/account/change-password` (guarded, validates match, shows success or error).
8. Added a visible "Forgot your password?" link to both login pages plus a reset-success banner driven by the `reset=success` query parameter.
9. Made `/forgot-password` and `/reset-password` public in both `AuthGuard` components and hidden from `AccountBar`.
10. Documented every Sprint 3 environment variable in the service `.env.example`. `.env`, `password_resets_db.json`, `__pycache__/`, and `*.pyc` are excluded from version control.

Validation performed:
1. `uv run python -m py_compile` passed for all changed backend modules.
2. `uv run python Supply_directory_API/tests/test_password_recovery.py` passed all 19 checks against an isolated temporary TinyDB with the Resend call stubbed: registration, unknown-address `200` with no send, known-address `200` with one send, 15-60 minute expiry, access-token-as-reset-token rejection, successful reset, old-password rejection, new-password login, single-use replay `400`, expired-token `400`, malformed-token `400`, unauthenticated `401`, wrong-current-password `400`, successful change, and bcrypt (non-plaintext) storage.
3. Live Resend send succeeded from the service context (`onboarding@resend.dev` -> `delivered@resend.dev`), confirming the API key, sender, and HTML/text payload are accepted.
4. `npm run lint` and `npm run build` passed in `uis/backoffice` and `uis/talent-pipeline-tracker`. Both builds emit `/forgot-password`, `/reset-password`, and `/account/change-password`.
5. `git diff --check` passed (only benign CRLF notices).
6. Confirmed `suppliers_db.json` is unmodified, `password_resets_db.json` is not created in the repo by the test run, and `.env` remains untracked.

Remaining risks / notes:
1. The Resend sandbox sender (`onboarding@resend.dev`) only delivers to the account owner's inbox. Sending to arbitrary recipients in a real evaluation requires a domain-verified sender in `RESEND_FROM_EMAIL`.
2. The service `.env` originally contained a typo (`onboarding@resend.com`); it was corrected to `onboarding@resend.dev` in this session with developer approval to edit the protected `.env`.
3. TinyDB has no transactions. Reset consumption marks the token used before the password write; a crash between the two leaves a spent token with the old password, which is an acceptable failure mode because the user can request a fresh link.
4. Pre-existing tracked `__pycache__/*.pyc` files remain in version control. They were restored to avoid diff noise, and new `__pycache__/` and `*.pyc` entries were added to `.gitignore`; fully untracking the existing files is a separate cleanup that needs approval.
5. Browser end-to-end verification (forgot -> email link -> reset -> new login -> change password) still needs a running API with the corrected `.env` and a real recipient address.

# Sprint 2 Internal frontend authentication (2026-09-15)

Scope changed:
1. `uis/backoffice/lib/auth/` (new): `types.ts`, `storage.ts`, `client.ts`, `session.ts`.
2. `uis/backoffice/components/auth/` (new): `AuthGuard.tsx`, `AccountBar.tsx`.
3. `uis/backoffice/app/login/page.tsx`, `app/register/page.tsx`, `app/account/profile/page.tsx` (new).
4. `uis/backoffice/app/layout.tsx`, `app/suppliers/page.tsx`, `.gitignore`, `.env.example`.
5. `uis/talent-pipeline-tracker/lib/auth/` (new): `types.ts`, `storage.ts`, `client.ts`, `session.ts`.
6. `uis/talent-pipeline-tracker/components/auth/` (new): `AuthGuard.tsx`, `AccountBar.tsx`.
7. `uis/talent-pipeline-tracker/app/login/page.tsx`, `app/register/page.tsx`, `app/account/profile/page.tsx` (new).
8. `uis/talent-pipeline-tracker/app/layout.tsx`, `lib/api/client.ts`, `.gitignore`, `.env.example`.

What changed:
1. Added app-local auth utilities to both internal apps: token storage in `localStorage` (`nexova.auth.token`), client-side JWT `exp` validity check, an authorized fetch wrapper that sets `Authorization: Bearer <token>`, and automatic session clearing plus `/login` redirect on any `401`.
2. Added a client `AuthGuard` mounted in each root layout. It redirects unauthenticated users to `/login` (preserving a `next` return path) and treats `/login` and `/register` as public. Next.js middleware was deliberately not used, per AUTH-02.
3. Added `AccountBar` (profile link + logout) rendered globally on authenticated views in both apps.
4. Added `/login`, `/register`, and `/account/profile` routes to both apps. Registration submits `email`, `password`, and optional `name`/`phone`/`address` to `POST /users`, then immediately `POST /auth/login`, stores the token, and redirects to the authenticated home view. Registration shows field-level validation errors.
5. Profile pages read `GET /auth/me` and display account email plus profile name/phone/address, saving changes through `PUT /profiles/me`.
6. Backoffice supplier requests (`GET`/`POST`/`PATCH`) now go through the authorized wrapper. Tracker's shared API client attaches the token to `PROJECT_API_URL` requests and clears the session on `401`.
7. Backoffice auth routes use the existing `NEXT_PUBLIC_SUPPLIERS_API_URL`. Tracker auth/profile routes use a new `NEXT_PUBLIC_AUTH_API_URL` (default `http://localhost:8000`), while `PROJECT_API_URL` continues to serve candidate records.
8. Documented env variables in both `.env.example` files and added a `!.env.example` negation to both `.gitignore` files so the examples are committable.
9. `uis/website` was left fully public and untouched.

Validation performed:
1. `npm run lint` inside `uis/backoffice` passed with zero errors and zero warnings.
2. `npm run lint` inside `uis/talent-pipeline-tracker` passed with zero errors and zero warnings.
3. `npm run build` inside `uis/backoffice` passed; generated `/`, `/account/profile`, `/incidents`, `/login`, `/register`, `/suppliers`.
4. `npm run build` inside `uis/talent-pipeline-tracker` passed; generated `/`, `/account/profile`, `/candidates/new`, `/login`, `/register`, plus the dynamic `/candidates/[id]` and `/candidates/[id]/edit` routes.
5. `git diff --check` passed (only a benign CRLF warning for `uis/talent-pipeline-tracker/lib/api/client.ts`).
6. In-process FastAPI `TestClient` smoke test ran against an isolated temporary TinyDB and passed all 20 checks: register `201` with `user` role and no password leakage, short-password `422`, login `200` with bearer token, authorised `GET /auth/me` with linked profile, `PUT /profiles/me` persisted, protected `GET /suppliers` `401` without token and `200` with token, malformed and expired tokens `401`, duplicate registration `409`, wrong password `401`, CORS preflight allowed for `http://localhost:3000`, and cleanup delete `200` followed by token `401`. The tracked `suppliers_db.json` was not modified.

Remaining risks / notes:
1. Tokens are stored in `localStorage` as required by AUTH-02, so they are readable by any script on the origin; XSS exposure is inherent to that contract.
2. `uis/talent-pipeline-tracker` now sends the Nexova JWT to its external `PROJECT_API_URL`. If that external API rejects the token with `401`, the shared client clears the session and redirects to `/login`. The external API must accept the JWT for protected record operations to work end-to-end.
3. `uis/backoffice` incident analyzer routes are session-guarded in the UI, but the analyzer FastAPI endpoints have no JWT support, so those requests remain unauthenticated.
4. Browser end-to-end checks (register, login, redirect, profile update, logout, expired token) still need a running supplier-directory API with `JWT_SECRET_KEY` configured and matching CORS origins.

## Supplier directory API CORS enablement (2026-08-30)

Scope changed:
1. `backrooms/services/Supply_directory_API/main.py`

What changed:
1. Added FastAPI `CORSMiddleware` to the Supplier Directory API entrypoint.
2. Added configurable `SUPPLIERS_ALLOWED_ORIGINS` environment variable with defaults for local backoffice origins (`http://localhost:3000,http://localhost:3001`).
3. Enabled browser preflight compatibility for supplier CRUD endpoints by allowing all methods and headers.

Validation performed:
1. `python -m py_compile main.py` from `backrooms/services/Supply_directory_API` passed.

Remaining risks / notes:
1. If the frontend runs on a different origin, it must be included in `SUPPLIERS_ALLOWED_ORIGINS` before launching the API.

# Sprint 1 API authentication (2026-09-12)

Scope changed:
1. `backrooms/services/Supply_directory_API/models.py`
2. `backrooms/services/Supply_directory_API/database.py`
3. `backrooms/services/Supply_directory_API/auth/`
4. `backrooms/services/Supply_directory_API/routes/auth.py`
5. `backrooms/services/Supply_directory_API/routes/users.py`
6. `backrooms/services/Supply_directory_API/routes/profiles.py`
7. `backrooms/services/Supply_directory_API/routes/suppliers.py`
8. `backrooms/services/Supply_directory_API/main.py`
9. `backrooms/services/Supply_directory_API/.env.example`
10. `backrooms/services/pyproject.toml`

What changed:
1. Added TinyDB-backed users and profiles with role validation for `admin`, `manager`, and `user`.
2. Added bcrypt password hashing, configurable JWT signing/expiry, bearer-token decoding, and reusable `get_current_user` dependency.
3. Added full user routes under `/users`, authentication routes under `/auth`, and profile routes under `/profiles`.
4. Added owner/admin authorization for individual user credentials, admin-only role changes, linked profile deletion, and profile ownership through `/profiles/me`.
5. Protected all six supplier routes. Authenticated users can read; only admins and managers can create, update, or delete supplier records.
6. Added non-secret JWT and CORS configuration documentation in `.env.example`.

Validation performed:
1. `uv run python -m py_compile` passed for all changed API, auth, and route modules.
2. `uv sync --project backrooms/services` completed and runtime imports for `passlib` and `jose` passed.
3. OpenAPI inspection confirmed `/users`, `/auth`, `/profiles/me`, and all supplier routes are mounted.
4. `PYTHONPATH=.. uv run python -m services.Supply_directory_API.routes.seed` passed with `Inserted records: 0`.
5. Bcrypt/JWT primitive smoke test passed, including token subject decoding.
6. HTTP smoke test passed for registration, login, profile update, unauthenticated `401`, malformed-token `401`, and cleanup.
7. Authorization/expiry smoke test passed for cross-user `403`, regular-user supplier write denial, authenticated supplier reads, and expired-token `401`.
8. `git diff --check` passed.

Remaining risks / notes:
1. Editor diagnostics may report `passlib` and `jose` as unresolved when Pylance is pointed at a different interpreter; the synchronized service interpreter imports both successfully.
2. HTTP tests required ephemeral `httpx2` because the installed Starlette TestClient expects that optional package; it was supplied with `uv run --with httpx2` without changing project metadata.
3. TinyDB user/profile creation uses compensating cleanup if profile insertion fails; TinyDB does not provide a multi-table transaction.

## Backoffice supplier directory route (2026-08-30)

Scope changed:
1. `uis/backoffice/app/suppliers/page.tsx`
2. `uis/backoffice/app/globals.css`
3. `uis/backoffice/app/page.tsx`
4. `uis/backoffice/app/incidents/page.tsx`

What changed:
1. Added new Next.js route page at `/suppliers` to manage Nexova supplier directory records using the Supply Directory API.
2. Implemented full supplier list UI with required fields from context: name, country, categories, monthly rate, and status.
3. Added client-side country and category filters that call `GET /suppliers` with query parameters and update list results without page reload.
4. Added new supplier registration form wired to `POST /suppliers`, with client-side required-field checks and API error message handling.
5. Added per-row rate update controls wired to `PATCH /suppliers/{id}/rate` and status toggle controls wired to `PATCH /suppliers/{id}/status`, with immediate row updates after API responses.
6. Added status badges to visually distinguish active vs suspended suppliers and renewal-date highlighting for contracts due within 60 days.
7. Updated backoffice navigation menus so Supplier Directory is reachable from the main overview sidebar and incidents page sidebar.

Validation performed:
1. `npm run lint` inside `uis/backoffice` passed.
2. `npm run build` inside `uis/backoffice` passed and generated `/suppliers` route.

Remaining risks / notes:
1. Route requires `NEXT_PUBLIC_SUPPLIERS_API_URL` (defaults to `http://localhost:8000`) and a running Supplier Directory API with CORS allowed for the backoffice origin.


## Supply directory seed migration to routes module (2026-08-30)

Scope changed:
1. `backrooms/services/Supply_directory_API/routes/seed.py`
2. `backrooms/services/Supply_directory_API/seed.py`

What changed:
1. Moved TinyDB seeding execution logic (`supplier_exists` and `main`) into `routes/seed.py` so seed data and seeding behavior live in one module.
2. Kept root `seed.py` as a compatibility wrapper that imports and delegates to `routes.seed.main`.

Follow-up cleanup:
1. Updated `pyproject.toml` script entry from `seed:main` to `routes.seed:main`.
2. Removed obsolete root `seed.py` wrapper from `backrooms/services/Supply_directory_API`.
3. Removed `seed.py` from Hatch wheel include list.

Validation performed:
1. `python -m py_compile backrooms/services/Supply_directory_API/routes/seed.py backrooms/services/Supply_directory_API/seed.py` passed.
2. `uv run seed` from `backrooms/services/Supply_directory_API` passed (`Inserted records: 0`).

Remaining risks / notes:
1. If future packaging changes remove top-level module resolution, imports may need to switch to package-relative style.

## Supply directory TinyDB routes (2026-08-28)

Scope changed:
1. `backrooms/services/Supply_directory_API/routes/suppliers.py`

What changed:
1. Added full FastAPI router for supplier directory management backed by local TinyDB file storage (`suppliers_db.json`).
2. Implemented required endpoints: create, list (with optional `country` and `category` filters), get by ID, update monthly rate, update status, and delete by ID.
3. Enforced API behavior aligned to context constraints:
   - invalid input types/values handled by FastAPI/Pydantic validation (`422`)
   - missing supplier IDs return `404`
   - rate updates automatically refresh `updated_at` timestamp
4. Route responses include the TinyDB-assigned document ID as `id`.

Validation performed:
1. `python -m py_compile backrooms/services/Supply_directory_API/routes/suppliers.py` passed.
2. Editor diagnostics for the route module reported no errors.

Remaining risks / notes:
1. Follow-up HTTP integration tests can be added once local test-client dependency chain is standardized.

## Supply directory app wiring and seeder (2026-08-28)

Scope changed:
1. `backrooms/services/Supply_directory_API/main.py`
2. `backrooms/services/Supply_directory_API/seed.py`
3. `backrooms/services/Supply_directory_API/routes/suppliers.py`
4. `backrooms/services/Supply_directory_API/pyproject.toml`

What changed:
1. Wired the FastAPI app entrypoint in `main.py` and mounted the supplier router.
2. Added root `seed.py` that validates all seed suppliers through Pydantic, inserts only missing records into TinyDB, and prints inserted-record totals.
3. Made route imports compatible with service-local execution (`from models import ...`).
4. Added local `pyproject.toml` with dependencies and console script mapping so `uv run seed` executes directly.

Validation performed:
1. `python -m py_compile` passed for `main.py`, `seed.py`, and `routes/suppliers.py`.
2. Seeder direct execution passed:
   - first run inserted 15 records
   - second run inserted 0 records (duplicate-safe)
3. `uv run seed` passed and executed the configured seed command (`Inserted records: 0` on current DB state).
4. Direct route-function smoke test passed for create/list/get/rate-update/status-update/delete.
5. Editor diagnostics reported no errors in changed Python files.

Remaining risks / notes:
1. FastAPI `TestClient`-based HTTP smoke testing in this environment is currently blocked by missing optional package `httpx2` from the local Starlette test dependency chain.

## Supply directory DB init centralization (2026-08-30)

Scope changed:
1. `backrooms/services/Supply_directory_API/database.py`
2. `backrooms/services/Supply_directory_API/routes/suppliers.py`
3. `backrooms/services/Supply_directory_API/routes/seed.py`

What changed:
1. Moved TinyDB initialization and suppliers table accessor into `database.py`.
2. Updated supplier routes and seeder to use the shared database helpers.
3. Removed duplicated DB path/table initialization from route and seed modules.

Validation performed:
1. `uv run python -m py_compile database.py routes/suppliers.py routes/seed.py main.py` passed.
2. `uv run seed` passed (`Inserted records: 0` with current seeded DB state).
3. Editor diagnostics reported no errors in changed files.

## Incident analyzer CORS fix (2026-08-23)

Updated `backrooms/services/APIs/analyzer-api.py` with explicit CORS support for the local backoffice origins on ports `3000` and `3001`. Additional origins can be supplied through `ANALYZER_ALLOWED_ORIGINS` as a comma-separated list.

Validation performed:
1. Python syntax compilation passed.
2. FastAPI CORS preflight for `http://localhost:3000` returned `200` with the expected `Access-Control-Allow-Origin` header.

Remaining risk: deployed frontend origins must be included in `ANALYZER_ALLOWED_ORIGINS`.

## Dedicated incident analyzer route (2026-08-23)

Added `uis/backoffice/app/incidents/page.tsx` as a separate Nexova backoffice page for incident CSV intake and analysis. The page supports file selection and drag/drop, calls the FastAPI analyzer through `NEXT_PUBLIC_ANALYZER_API_URL` (default `http://localhost:8000`), shows loading, validation error, completion, quality, category, status, and satisfaction states, and links to the aggregate `results.csv` export. Added route-specific responsive styling to `uis/backoffice/app/globals.css`.

Validation performed:
1. `npm run lint` inside `uis/backoffice` passed.
2. `npm run build` inside `uis/backoffice` passed and generated `/` plus `/incidents`.
3. Pylance diagnostics reported no errors for either route.

Remaining risk: the browser needs the FastAPI analyzer running and, when hosted on another origin, matching CORS configuration and `NEXT_PUBLIC_ANALYZER_API_URL`.

## Nexova incident analyzer API (2026-08-21)

Added `backrooms/services/APIs/api.py` with FastAPI endpoints for multipart CSV analysis and aggregate CSV export. The API reuses `scripts/CSV_analyzer/analyze.py`, returns JSON-safe metrics, keeps the latest successful result in memory, rejects empty or invalid UTF-8/CSV uploads with descriptive `400` responses, and returns `404` when no result is available to export.

Validation performed:
1. `python -m py_compile backrooms/services/APIs/api.py` passed.
2. Pylance diagnostics for the API file reported no errors.
3. In-process route smoke test passed for valid analysis, downloadable export, and empty-file rejection.
4. Added repository-root path bootstrap after FastAPI CLI reported `ModuleNotFoundError: No module named 'scripts'` when launched with `fastapi dev api.py`.

Remaining risk: the latest analysis is process-local and will be lost on restart or split across workers until persistent storage is introduced.

## Backend architecture proposal (2026-08-17)

Added `docs/Backend-Architecture-Proposal.md` as a Nexova-specific proposal for a modular layered FastAPI monolith. The document covers domain and module boundaries, candidate and notes routers, future vacancy and selection-process domains, persistence and API contract decisions, frontend/backend separation, environment configuration, CORS, security, observability, risks, and an evolution path. It cites official FastAPI and MDN CORS guidance and anchors decisions in the current tracker API consumer and selection models.

Validation performed:
1. `git diff --check -- docs/Backend-Architecture-Proposal.md` passed.
2. Required proposal sections were confirmed with a targeted text search.
3. No backend code, UI code, infrastructure, secrets, or lockfiles were modified.

## Scoped website Home-page rule (2026-08-11)

Added `.agents/rules/website-home-page.md` with an explicit scope limited to `uis/website/app/page.tsx`. The rule preserves Nexova Home-page context and boundaries the application route, other UIs, shared styles, and assets from implicit changes.

Validation performed:
1. `git diff --check` passed for the rule change.
2. Repository status confirmed the new rule is present; unrelated existing changes were left untouched.

## Reusable UI components skill (2026-08-10)

Added `.agents/skills/reusable-ui-components/SKILL.md` to guide detection and extraction of recurring UI layouts into focused, typed, accessible components. The skill covers component boundaries, composition, anti-patterns, consumer replacement, and responsive validation.

Validation performed:
1. Skill frontmatter inspected successfully.
2. `git diff --check` passed for the new skill file.

## Backoffice business logic integration (2026-08-05)

Scope changed:
1. `scripts/src/sample-usage.ts`
2. `uis/backoffice/app/page.tsx`
3. `uis/backoffice/app/globals.css`
4. `uis/backoffice/app/layout.tsx`
5. `uis/backoffice/next.config.ts`

What changed:
1. Replaced the default Next.js starter route at `uis/backoffice/` with a dedicated Nexova talent operations dashboard.
2. Imported the existing sample data and calculated results directly from `scripts/src/sample-usage.ts`; no business logic was copied into the UI.
3. Rendered visible business-logic output for vacancy details, candidate ranking, validation status, average salary, vacancy fill rate, seniority distribution, top skills, status counts, and normalized email search.
4. Removed the import-time `console.log` from `scripts/src/sample-usage.ts` so it can be safely consumed by the Next.js application.
5. Configured Turbopack to use the monorepo root and allow the backoffice to bundle the original shared `scripts` directory.
6. Made the backoffice navigation persist during scrolling with a viewport-sticky desktop sidebar and sticky mobile top navigation.

Validation performed:
1. `npm run lint` inside `uis/backoffice` (passed).
2. `npm run build` inside `uis/backoffice` (passed; static `/` route generated).
3. Manual runtime verification at `http://localhost:3000/` (passed; dashboard rendered shared script results).
4. Browser scroll verification (passed; sidebar retained `position: sticky` at the viewport edge while viewing the reports section).

Remaining risks / notes:
1. The dashboard currently uses the repository sample data and has no API, authentication, or CRUD integration.

## Website migration update (2026-08-03)

Scope changed:
1. `uis/website/app/page.tsx`
2. `uis/website/app/globals.css`
3. `uis/website/app/layout.tsx`
4. `uis/website/app/application/page.tsx`
5. `uis/website/public/assets/*` (copied from `uis/landing_page/assets/*`)

What changed:
1. Replaced default Next starter home with a Nexova landing page recreation that mirrors the static `uis/landing_page/index.html` structure:
   - sticky header and anchor navigation
   - hero section with CTA
   - services cards (3 columns)
   - why-Nexova section
   - contact section and branded footer
2. Ported interaction and animation behavior to Next styles:
   - hero background pan
   - CTA pulse and hover transitions
   - service-card hover lift/zoom
   - reveal-on-scroll with IntersectionObserver
   - reduced-motion accessibility fallback
3. Added Organization JSON-LD markup on the Next home page.
4. Updated site metadata in the Next layout to reflect Nexova SEO context.
5. Fully migrated `uis/landing_page/application.html` + `validation.js` behavior to Next route `uis/website/app/application/page.tsx`:
   - complete form fields
   - all required validation rules and exact error messages
   - live validation events (input/blur/change)
   - comments remaining counter with over-limit warning
   - policy checkbox enforcement
   - success modal with close/backdrop/escape behavior
   - reset handling and scroll-to-top on successful simulated submit

Validation performed:
1. `npm run lint` inside `uis/website` (passed).
2. `npm run build` inside `uis/website` (passed, static routes `/` and `/application` generated).

Remaining risks / notes:
1. Form submission is currently simulated client-side (no API integration), matching the original static milestone behavior.

## Audit summary (2026-08-03)

Audited folders:
1. `uis/landing_page`
2. `scripts`
3. `uis/talent-pipeline-tracker`

## Current status by area

### `uis/landing_page`

Status: Functional for milestone-style static delivery.

Completed:
1. Company-aligned landing structure with required sections and CTA.
2. Separate application page with required candidate intake fields.
3. Client-side validation for key constraints and expected messages.
4. Company-service redirection message for non-candidate inquiries.
5. Organization schema markup included.

Gaps and risks:
1. No automated test coverage for validation logic.
2. Tailwind CDN approach is simple but not optimized for production bundling.
3. Language mode is currently single-language (English), while bilingual support is recommended.

### `scripts`

Status: Core TypeScript logic implemented and organized.

Completed:
1. Domain models for candidate, vacancy, and process entities.
2. Filtering, sorting, and searching utilities.
3. Candidate scoring, ranking, grouping, and reporting functions.
4. Validation utilities for candidate and vacancy constraints.
5. Sample usage file that exercises main utilities.

Gaps and risks:
1. No formal automated tests were found.
2. README is generic and does not yet document concrete script execution workflows.
3. No dedicated scripts package configuration was identified in this folder.

### `uis/talent-pipeline-tracker`

Status: Major milestone requirements are implemented.

Completed:
1. Candidate list route with async fetch, loading/error states, filters, search, and pagination behavior.
2. Candidate detail route with full field display plus status/stage updates.
3. Notes workflow: list, add, and delete.
4. Candidate create route and candidate edit route.
5. API abstraction layer and TypeScript types for payloads and records.

Gaps and risks:
1. No automated test suite found for pages, components, or API integration.
2. Workspace currently includes `.next/` and `node_modules/` inside this app path; this can hide real diffs and slow audits.
3. Environment setup depends on `PROJECT_API_URL`; missing variable causes runtime failure by design.

## Nexova CSV analyzer implementation (2026-08-19)

Added `scripts/CSV_analyzer/analyze.py` to process the Nexova support incident CSV export. The script validates the documented record rules, reports valid/invalid totals and breakdowns, calculates category/status/satisfaction metrics from valid records, prompts for optional aggregate export to `results.csv`, and never includes customer email values in output.

Validation performed:
1. `python -m py_compile scripts/CSV_analyzer/analyze.py` passed.
2. Exact synthetic distribution check passed for 100 total rows, 96 valid rows, 4 invalid rows, all category/status counts, score histogram, and 3.84 average satisfaction.
3. Generator-input check passed after making the analyzer materialize its input once.
4. The provided `scripts/CSV_analyzer/incidents-nexova.csv` produced the exact documented totals and metric values.
5. The real CSV export branch passed and produced aggregate-only output without email fields or addresses.

Remaining risk: no known functional risk remains for the documented CSV input. The generated `results.csv` was created in a temporary directory for validation and removed afterward.

## Recommended next steps

1. Replace root `CONTEXT.md` placeholder with the canonical company context to reduce ambiguity across folders.
2. Add minimal automated coverage:
   - unit tests for `scripts/src/utils/*`
   - integration/UI tests for tracker critical flows
   - validation tests for landing form rules.
3. Add lightweight runbooks to each audited folder describing install/run/test commands and expected env vars.
4. Ensure build artifacts and dependency directories are excluded from version-control workflows and audit scopes.
5. Create a short acceptance checklist that maps each milestone requirement to concrete file evidence for faster final review.

## Governance setup completed (2026-08-03)

1. Added root agent contract at `AGENTS.md` with required memory-bank read order, mandatory pre-commit workflow, and protected paths requiring explicit confirmation.
2. Added always-active development rule at `.agents/rules/context-and-change-control.md`.
3. Added reusable audit skill at `.agents/skills/nexova-milestone-audit/SKILL.md` with documented inputs and verifiable acceptance criteria.

## RTS Part 2 — WebSocket chat streaming (2026-12-08)

Scope: stream the existing first-line support agent's answer token by token over an authenticated WebSocket, let the user interrupt and redirect a generation, and rehydrate the same conversation after a reconnect. The agent's routing, tools, memory, and the REST `POST /agent/query` path are unchanged.

Implemented:

1. `support_agent/streaming.py` token-sink registry and `GenerationAborted` (`BaseException`), plus an optional `on_token` streaming path in `data/pipelines/rag.py`; `nodes.generate_answer` only streams when a chat sink is registered.
2. `support_agent/chat/` package: `models` (ChatSession/ChatMessage/Generation), `events` (briefing contract plus `generation_started`, `generation_finalized`, `error`), `hub` (in-memory per-session pub/sub channel, transcript, one active generation, abort/drop-late-event semantics), `runner` (per-turn LangGraph thread, custom stream mode, abort, finalize), and `router` (`POST/GET /chat/sessions`, `WS /chat/ws?token=&session_id=`).
3. Owner-only JWT authentication for the socket (query param) and HTTP session endpoints, reusing `resolve_user_from_token` extracted from the backoffice auth dependency.
4. Backoffice UI: pure `lib/chat.ts` protocol/reducer, `lib/chat-session.ts`, `hooks/useAssistantChat.ts` (session ensure, native WebSocket, progressive backoff, snapshot rehydration, 4401/4404 recovery), and a refactored `AssistantChat` with live tokens, interrupted badges, "Send & interrupt", a polite connection status line, and reduced-motion-safe CSS.
5. `docs/realtime-websocket/design.md` with the event table, streaming/abort design, per-turn thread rationale, guardrail tradeoff, and manual verification.

Validation:

1. `./.venv/Scripts/python.exe -m pytest -q` from `backrooms/services` — 800 passed.
2. `npx jest --runInBand` from the repository root — 225 passed across 24 suites.
3. `npx tsc --noEmit -p uis/backoffice/tsconfig.json`, `npm run lint`, and `npm run build` in `uis/backoffice` — pass.
4. New contract/integration coverage includes auth rejection before accept, snapshot ordering, token sequence/order, genuine abort with no late tokens, a new assistant turn, reconnect rehydration, two subscribers sharing one generation, malformed frames, and the unchanged non-streaming RAG path.
5. Live Docker-stack verification: a policy question streamed 34 token chunks; interrupting after three chunks preserved 48 characters as `interrupted`, started a new message id, and a reconnect snapshot restored the `user / assistant:interrupted / user / assistant:completed` transcript. The redirected turn completed via `generation_finalized` (deterministic path; no fabricated tokens).

Remaining risks / notes:

1. The hub and chat history are in memory: the Inventory API must run one uvicorn process. Reconnect survives network drops but not a process restart; the UI detects the 404/4404 and creates a new session.
2. Output guardrails run after tokens. `generation_finalized` replaces the bubble and the UI notes the update; a blocked draft is briefly visible, the unavoidable tradeoff for real token streaming.
3. Each turn uses a fresh checkpoint thread; checkpoint retention/cleanup is out of scope.
4. Interrupting a tool-only turn silences the UI and drops late events immediately; the underlying node may finish server-side and could still produce a memory proposal (rare).
5. The JWT travels in the WebSocket query string, as the briefing requires. The application never logs message or token text, but uvicorn/proxy access logs should redact the query string in production; use WSS/HTTPS.

# Assistant chat UI workshop (2026-12-08)

Scope changed:

1. `uis/backoffice/app/assistant/page.tsx` — dropped the tall hero and switched the route to `pageClassName="assistant-page"`.
2. `uis/backoffice/components/assistant/` — rewrote `AssistantChat.tsx` as the container; added `AssistantWorkspaceBar`, `ChatTranscript`, `ChatMessage`, `ChatComposer`, `ChatStatus`, `ChatEmptyState`, `AssistantMarkdown`, and `icons`.
3. `uis/backoffice/hooks/` — `useAssistantChat` now returns `ChatSendResult` and `clearError`; added `useSmoothText` and `usePrefersReducedMotion`.
4. `uis/backoffice/lib/` — `chat.ts` gained `createdAt`, fatal-error handling, `findRetryText`, and `CHAT_MESSAGE_MAX_LENGTH`; added `chat-status`, `chat-time`, `chat-composer`, `smooth-text`, `clipboard`, and `chat-links`.
5. `uis/backoffice/app/globals.css` — replaced the old assistant block with the full-height workspace, compact bar, bubbles, statuses, composer, markdown, link dialog, responsive nav, focus, and reduced-motion rules.
6. `uis/backoffice/components/backoffice/BackofficeShell.tsx` — scrolls the active mobile nav item into view.
7. `jest.config.js`, `jest.setup.js`, `uis/backoffice/test/mocks/` — split Jest into `unit` (node) and `backoffice-ui` (jsdom) projects with a backoffice `@/` mapper, React de-duplication, and Streamdown / stick-to-bottom mocks.
8. `package.json`, `package-lock.json`, `uis/backoffice/package.json`, `uis/backoffice/package-lock.json` — added `streamdown@2.7.0`, `use-stick-to-bottom@1.1.6`, and the jsdom/RTL test toolchain.

Skills applied: `agent-chat-ui` (WORK, STREAMING, COMPOSER, MOTION), `frontend-design`, `accessibility`, `reusable-ui-components`, and `vercel-react-best-practices`.

What changed:

1. The chat is now a bounded workspace with a 52rem centered column, an internal scroll area, and a composer pinned below it; the compact teal bar carries the session id and live status. The old page hero was removed. A translated skip link opens the composer, and the floating account pill gets reserved bottom clearance.
2. User turns render as right-aligned mint bubbles; assistant answers render full-width through Streamdown, with safe markdown (lists, tables, code, links), a status line, timestamps, copy, and Resend for failed answers. Memory proposals use a decision card with an approved/discarded outcome.
3. Streaming is paced by an adaptive character buffer; the status line shows thinking/responding/reconnecting/offline, the transcript sticks to the bottom, and a latest-message button returns after the reader scrolls away.
4. The composer auto-grows, sends on Enter, keeps Shift+Enter for newlines, ignores IME composition, and keeps the draft when a send is refused. Empty-state suggestions fill the composer instead of sending.
5. The reducer now stamps live messages with `createdAt`, keeps snapshot `created_at`, and turns fatal `error` events into a failed answer (partial text preserved, active turn cleared, inline alert + Resend) while recoverable protocol errors only surface in the transcript notice.
6. Markdown links use Streamdown's hardened rehype pipeline; external http(s) links require a confirmation showing the full address, same-site/mail/tel links open directly, and unsafe schemes are blocked and rendered as text.

Validation performed:

1. `npx tsc --noEmit` in `uis/backoffice` passed.
2. `npm run lint` in `uis/backoffice` passed.
3. `npm run build` in `uis/backoffice` passed; `/assistant` is generated.
4. `npx jest --runInBand` from the repository root passed: 292 tests across 35 suites in the `unit` and `backoffice-ui` projects.
5. Live Docker verification: rebuilt and recreated the UI (`docker compose up -d --build --renew-anon-volumes ui`); `/assistant` returned 200. Headless Chromium logged in, confirmed a suggestion fills the composer, sent a question, received a streamed answer, captured desktop and 390x844 mobile screenshots, rendered a markdown preview with lists/table/code, opened the external-link confirmation, and reported zero console errors.
6. The temporary preview route and disposable test account were removed; `suppliers_db.json` was restored from the pre-test backup, and generated `__pycache__` changes were reverted.

Test exemption: the CSS and responsive visual rules are presentation-only and exempt under `.agents/rules/test-coverage.md`; the functional reducer, composer, message, transcript, markdown-wrapper, and hook behaviour is covered by the new unit and jsdom tests.

Remaining risks / notes:

1. Streamdown loads in the `/assistant` bundle; syntax highlighting (`@streamdown/code`) was intentionally not added. If code-heavy answers become common, lazy-load the highlighter.
2. Retry is labelled **Resend** because the protocol has no regenerate event; it creates a new user turn and the echo appears again. A true regenerate needs a backend contract addition.
3. Smooth-text updates the active answer per animation frame. It is isolated to the streaming message, but a low-end device may need the per-character fade disabled before the pacing.
4. The `100dvh` workspace plus the fixed account pill was verified at desktop and 390x844; iOS keyboard/visual-viewport behaviour and very short laptop heights still need a real-device check.
5. No backend or protocol changes were made. Stop-without-sending, new-conversation, history/search, attachments, and queueing remain out of scope for this pass.
