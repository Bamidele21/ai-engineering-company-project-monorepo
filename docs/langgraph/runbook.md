# Nexova Support Agent — runbook

## Prerequisites

1. The Qdrant collection `nexova_knowledge` is populated with the four Nexova
   knowledge-base documents (15 points, 1024-dim cosine in this milestone).
2. The `4GEEKS_*` model/credential variables are set.
3. For live traces, a valid `LANGSMITH_API_KEY` (or `LANGCHAIN_API_KEY`).
4. For live tool lookups, the incident and inventory databases are seeded and
   `DATABASE_URL` / `JWT_SECRET_KEY` are set.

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
| `AGENT_INCIDENT_TIMEOUT_SECONDS` | Incident tool deadline (default `5.0`) |
| `AGENT_INVENTORY_TIMEOUT_SECONDS` | Inventory tool deadline (default `5.0`) |
| `AGENT_ROUTING_LLM_DISABLED` | Set `1` to force the deterministic router (tests use this) |
| `DATABASE_URL` | Incident manager database read by the in-process tool |
| `JWT_SECRET_KEY` | Validates the bearer token on `/agent/query` |

`.env.example` documents all of the above. Never commit `.env` or the runtime
checkpoint database.

## Run the API

From `backrooms/services/Inventory-API` (the folder name contains a hyphen, so
the app is run as a standalone module root):

```bash
uvicorn main:app --reload --port 8001
```

or via the existing Compose stack. The support-agent graph is compiled during
the application lifespan.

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
# Nodes, graph, checkpoints, tracing, routing, tool, and the endpoint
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

This runs E1–E13 against the real Qdrant/LLM and the real incident/inventory
databases (E5/E7/E8 use an actual incident UUID; E10–E13 use real products; E7
and E12 force controlled timeouts) and writes sanitized JSON to:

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

`langgraph`, `langgraph-checkpoint-sqlite`, and their transitive dependencies
are declared in `backrooms/services/pyproject.toml`. After changing them:

```bash
cd backrooms/services
uv add <package>
uv export --frozen --no-dev --no-emit-project --no-hashes \
  --format requirements-txt -o requirements.txt
```

Rebuild the backend image so the container carries the new dependency set.

## Protected paths

Do not edit `CONTEXT.md`, `company-choice.md`, `data/raw/**`, `infra/**`,
`internal/**`, `mcps/**`, or any `.env` file without explicit approval. The
Sprint 1/2 work only reads `.env`; configuration examples go in `.env.example`.
