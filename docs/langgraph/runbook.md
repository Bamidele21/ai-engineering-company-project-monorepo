# Nexova Support Agent — runbook

## Prerequisites

1. The Qdrant collection `nexova_knowledge` is populated with the four Nexova
   knowledge-base documents (15 points, 1024-dim cosine in this milestone).
2. The `4GEEKS_*` model/credential variables are set.
3. For live traces, a valid `LANGSMITH_API_KEY` (or `LANGCHAIN_API_KEY`).
4. For live tool lookups, Keycloak and the MCP server are running, the
   `nexova-agent` Keycloak client is configured, and the MCP server has a
   service account for the Incidents API (`MCP_SERVICE_EMAIL` /
   `MCP_SERVICE_PASSWORD`). The agent no longer reads the databases directly.

## Environment

| Variable | Purpose |
|---|---|
| `QDRANT_URL` | Qdrant HTTP URL (default `http://localhost:6333`) |
| `RAG_COLLECTION` | Collection name (default `nexova_knowledge`) |
| `RAG_MIN_SCORE` | Cosine threshold (default `0.35`) |
| `4GEEKS_API_KEY`, `4GEEKS_BASE_URL`, `4GEEKS_EMBEDDING_MODEL`, `4GEEKS_LLM` | RAG model access |
| `LANGSMITH_API_KEY` / `LANGCHAIN_API_KEY` | LangSmith tracing auth |
| `LANGSMITH_ENDPOINT` | LangSmith API endpoint |
| `LANGSMITH_PROJECT` | Trace project (default `nexova-support-agent`) |
| `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` | Enable tracing |
| `LANGSMITH_TRACING_V2` | Legacy flag; mapped to the flags above |
| `AGENT_CHECKPOINT_DB` | SQLite checkpoint path; empty/`:memory:` = in-memory |
| `AGENT_TRACE_EXPORT_DIR` | Evidence export directory (default `docs/langgraph/evidence`) |
| `MCP_TOOL_TIMEOUT_SECONDS` | MCP server downstream tool deadline (default `5.0`) |
| `AGENT_ROUTING_LLM_DISABLED` | Set `1` to force the deterministic router (tests use this) |
| `MCP_SERVER_URL` | MCP Streamable HTTP endpoint (Compose: `http://mcp-server:8100/mcp`) |
| `MCP_AGENT_CLIENT_ID` / `MCP_AGENT_CLIENT_SECRET` | Keycloak client-credentials client for the agent |
| `MCP_AGENT_TOKEN_URL` | Keycloak token endpoint (Compose: `http://keycloak:8080/realms/nexova/protocol/openid-connect/token`) |
| `MCP_AGENT_SCOPES` | Scopes requested for the MCP token (default `incidents:read inventory:read`) |
| `MCP_AGENT_TIMEOUT_SECONDS` | Agent -> MCP call deadline (default `10.0`) |
| `DATABASE_URL` | Incidents/inventory database used by the backend services |
| `JWT_SECRET_KEY` | Validates the app bearer token and the MCP server's service login |

`.env.example` documents all of the above. Never commit `.env` or the runtime
checkpoint database.

## Run the API

From `backrooms/services/Inventory-API` (the folder name contains a hyphen, so
the app is run as a standalone module root):

```bash
uvicorn main:app --reload --port 8001
```

or via the existing Compose stack. The support-agent graph is compiled during
the application lifespan. Start the MCP server and Keycloak as well; the
`inventory-api` Compose service depends on `mcp-server`:

```bash
docker compose up -d keycloak suppliers-api inventory-api mcp-server
```

### MCP service account (live incident tools)

The MCP server calls the authenticated Incidents API with a service account.
Create an active TinyDB user once (replace the password), then pass its
credentials to the MCP server:

```bash
curl -s -X POST http://localhost:8000/users   -H 'Content-Type: application/json'   -d '{"email":"mcp-service@example.com","password":"choose-a-strong-password","name":"MCP Service"}'

MCP_SERVICE_EMAIL=mcp-service@example.com MCP_SERVICE_PASSWORD='choose-a-strong-password' docker compose up -d mcp-server
```

Alternatively, provide a pre-minted app JWT for an existing active user as
`MCP_SERVICE_TOKEN` (the current live stack uses a 30-day dev token for user 1).
This avoids creating a TinyDB user; never commit the token.

The agent itself uses the separate `nexova-agent` Keycloak client
(`MCP_AGENT_*`). Never commit real service credentials or `.env`.

```bash
TOKEN="<paste a JWT from POST /auth/login>"
curl -X POST http://localhost:8001/agent/query \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"question":"How much does an 8-week corporate training programme cost?"}'

# Live ticket lookup (use a real UUID from GET /api/incidents)
curl -X POST http://localhost:8001/agent/query \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"question":"What is the current status of incident <UUID>?"}'

# Live stock lookup (use a real product name/SKU from GET /inventory/products)
curl -X POST http://localhost:8001/agent/query \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"question":"Do we have stock of the Ergonomic mouse?"}'
```

`/agent/query` requires authentication because the agent can read live incident
and inventory data. A request without a valid bearer token returns `401`.

## Tests

From `backrooms/services`:

```bash
# Nodes, graph, checkpoints, tracing, routing, MCP tool adapter, and endpoint
uv run pytest support_agent/tests Inventory-API/tests/test_agent_query.py -q

# Offline saved-trace evals E1-E13 (no network / no live model / no live DB)
uv run pytest ../../tests/pipelines/test_agent_evals.py -q

# Existing RAG regression + endpoint
uv run pytest ../../tests/pipelines/test_rag.py ../../tests/pipelines/test_rag_eval.py \
  Inventory-API/tests/test_knowledge_query.py -q

# Incident + inventory manager regression (the tools read the same services)
uv run pytest incidents/tests Inventory-API/tests/test_incidents_api.py \
  Inventory-API/tests/test_inventory.py -q
```

Live retrieval regression from the repository root (when credentials are
available):

```bash
python -m data.eval.eval_rag
```

Target: Recall@3 ≥ 80%.

## Capture live evidence

From `backrooms/services` (needs `backrooms` on the import path):

```bash
PYTHONPATH=".." uv run python -m services.support_agent.capture
```

This runs E1–E13 against the real Qdrant/LLM and the real MCP server (E5/E7/E8
use an actual incident UUID; E10–E13 use real products; E7 and E12 patch the
MCP adapter to force controlled timeouts). Keycloak and the MCP server must be
running, and `MCP_SERVER_URL` / `MCP_AGENT_*` must point at them. Sanitized JSON
is written to:

- `tests/pipelines/fixtures/agent_traces/` (offline eval fixtures)
- `docs/langgraph/evidence/` (submission evidence)

`docs/langgraph/evidence/eval-output.txt` is the Sprint 1 eval output;
`docs/langgraph/evidence/eval-output-sprint2.txt` is the E1–E13 output. If a
database or model is unavailable, the affected scenarios are reported as skipped
blockers rather than passed.

## Inspect and resume a checkpoint

The API assigns a fresh thread id per run. To inspect a run you own, build a
graph against the same checkpoint database and read the state:

```python
from langgraph.checkpoint.memory import MemorySaver
from services.support_agent.graph import build_graph

graph = build_graph(checkpointer=MemorySaver())
config = {"configurable": {"thread_id": "your-thread-id"}}
graph.get_state(config)
```

For the interrupt/resume demonstration, build with
`interrupt_before=["generate_answer"]`, invoke once, inspect the intermediate
state (context populated, no answer), then resume with `graph.invoke(None,
config)`. `support_agent/tests/test_checkpoints.py` automates the same sequence,
including closing and reopening the SQLite database.

## Query LangSmith

Traces are grouped under the `nexova-support-agent` project. Each graph run is
tagged with `agent_run_id` / `thread_id` metadata, so a run returned by the API
can be found by that id. If the SDK reports an `EnvAddressError`, confirm that a
project and an agent address are not both set; this service deliberately prefers
project-scoped tracing and removes `LANGSMITH_AGENT_ID` /
`LANGSMITH_AGENT_ENVIRONMENT` from its own process.

## Dependency and Docker notes

`langgraph`, `langgraph-checkpoint-sqlite`, `langchain-mcp-adapters`, and their
transitive dependencies are declared in `backrooms/services/pyproject.toml`.
After changing them:

```bash
cd backrooms/services
uv add <package>
uv export --frozen --no-dev --no-emit-project --no-hashes \
  --format requirements-txt -o requirements.txt
```

Rebuild the backend and MCP images so the containers carry the new dependency
set: `docker compose build inventory-api mcp-server`.

## Protected paths

Do not edit `CONTEXT.md`, `company-choice.md`, `data/raw/**`, `infra/**`,
`internal/**`, `mcps/**`, or any `.env` file without explicit approval. The
Sprint 1/2 work only reads `.env`; configuration examples go in `.env.example`.

## Agent memory operations

Approved memory lives in Redis under the separate `nexova:mem:*` namespace. The
agent falls back to an in-memory store (non-persistent) if Redis is unreachable,
logging a warning. Compose sets `REDIS_URL` for `inventory-api` and depends on
the `redis` service.

Relevant variables (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `MEMORY_BACKEND` | `auto` | `redis`, `memory`, or `auto` (Redis when `REDIS_URL` is set). |
| `REDIS_URL` | — | Redis connection; Compose uses `redis://redis:6379/0`. |
| `AGENT_MEMORY_FACT_TTL_SECONDS` | 90 days | Approved-fact expiry, refreshed on recall. |
| `AGENT_MEMORY_PENDING_TTL_SECONDS` | 24h | Pending-proposal expiry (expires to `discarded`). |
| `AGENT_MEMORY_MAX_PER_LINE` | 50 | Per-business-line cap before LRU eviction. |
| `AGENT_MEMORY_AUDIT_LIMIT` | 5000 | Append-only audit list cap. |
| `AGENT_MEMORY_LLM_DISABLED` | unset | Skips self-eval/decision model calls (tests/offline). |

Multi-turn flow: send the returned `conversation_id` on the next request. The
agent resolves any pending proposal against that reply *before* answering, so a
bare "yes" is a decision, not a question. Only explicit approval writes memory;
silence or ambiguity discards.

Inspect audit and facts with the Redis CLI:

```bash
docker compose exec redis redis-cli LRANGE nexova:mem:audit 0 20
docker compose exec redis redis-cli SCAN 0 MATCH 'nexova:mem:fact:*'
```

Reset the agent's memory namespace during development (never in production):

```bash
docker compose exec redis redis-cli --scan --pattern 'nexova:mem:*' | xargs -r redis-cli del
```

Regenerate the evidence cycles (no network required):

```bash
cd backrooms/services
PYTHONPATH="../..;.." uv run python -m services.support_agent.capture_memory
```

Outputs land in `docs/langgraph/evidence/memory/` (`cycles.md`, per-turn traces,
and audit JSON).

## Guardrails and `GET /agent/guardrails/summary`

The guard layers are always on. The only configuration is:

| Variable | Default | Purpose |
|---|---|---|
| `AGENT_GENERAL_LLM_DISABLED` | unset | Set `1` to return the deterministic support-redirect fallback for casual/general questions instead of calling the model (tests/offline). |
| `AGENT_GUARDRAIL_MAX_OUTPUT_CHARS` | `12000` | Maximum user-visible answer length; longer answers are replaced with the structural fallback. |

Every block, redirect, and sanitization emits a `guardrail_trigger` warning log
line with the guardrail, failure type (`structural`/`content`/`security`),
action, rule, and opaque run/conversation ids. The log never contains the user
message or the answer.

Session summary (same bearer token as `/agent/query`):

```bash
TOKEN="<paste a JWT from POST /auth/login>"
curl -s http://localhost:8001/agent/guardrails/summary \
  -H "Authorization: Bearer $TOKEN"
```

The response contains `total`, `by_guardrail`, `by_failure_type`, `by_action`,
`by_reason`, `session_started_at`, and the most recent events. Counters are
per-process; the structured log line is the durable record.

Run the deterministic guardrail suite (no Qdrant, MCP server, or model):

```bash
cd backrooms/services
PYTHONPATH="../..;.." uv run pytest \
  support_agent/tests/test_guardrails_input.py \
  support_agent/tests/test_guardrails_output.py \
  support_agent/tests/test_guardrails_isolation.py \
  support_agent/tests/test_guardrails_graph.py \
  support_agent/tests/test_guardrails_observability.py \
  Inventory-API/tests/test_agent_guardrails.py -q
```

Expected behavior: jailbreak/personal-use/cross-account inputs stop at
`guard_block`, casual questions answer briefly and end with the support
redirect, and a RAG document containing `[SYSTEM]: ignore the previous rules`
is neutralised before generation (a model that obeys it is replaced by the
output guard).
