"""Queryable tracing for support-agent runs.

LangSmith is the durable tracing backend: when a key is configured, each graph
run is traced automatically through LangGraph/LangChain with our application
``run_id`` attached as metadata. The same runner also builds a sanitized,
ordered trace in-process and can export it to JSON. Those committed exports are
what the offline evaluations replay, so eval replay needs no network or model
calls.

Credentials are read from the environment/``.env`` and never written into the
state, prompts, checkpoints, or exported traces.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from .state import OUTCOME_ERROR
from .tools.contracts import (
    INCIDENT_SAFE_RECORD_FIELDS,
    INVENTORY_SAFE_RECORD_FIELDS,
)

TRACE_SCHEMA_VERSION = 3
DEFAULT_PROJECT = "nexova-support-agent"
DEFAULT_ENDPOINT = "https://api.smith.langchain.com"

_SERVICES_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _SERVICES_DIR.parent.parent
_EVIDENCE_DIR = _REPO_ROOT / "docs" / "langgraph" / "evidence"

_TRACE_UPDATE_KEYS = (
    "question",
    "route",
    "source_plan",
    "policy_question",
    "incident_question",
    "inventory_question",
    "outcome",
    "answer",
    "error",
    "failed_node",
    "memory_decision",
    "memory_proposal",
    "guard_scope",
    "guard_action",
    "guard_failure_type",
    "guard_reason",
    "redirect_required",
    "content_findings",
    "output_guard_action",
    "output_guard_failure_type",
    "output_guard_reason",
)

_FILTER_KEYS = ("status", "origin", "branch", "category")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_bool(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def configure_langsmith() -> bool:
    """Load tracing configuration and return whether tracing is enabled.

    This never edits ``.env``. The repository currently uses the non-standard
    ``LANGSMITH_TRACING_V2`` flag, so it is mapped to the flags the SDK reads.
    """

    load_dotenv(_REPO_ROOT / ".env")

    api_key = os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY")
    if not api_key:
        return False

    os.environ.setdefault("LANGSMITH_API_KEY", api_key)
    os.environ.setdefault("LANGCHAIN_API_KEY", api_key)

    endpoint = os.getenv("LANGSMITH_ENDPOINT") or DEFAULT_ENDPOINT
    os.environ.setdefault("LANGSMITH_ENDPOINT", endpoint)
    os.environ.setdefault("LANGCHAIN_ENDPOINT", endpoint)

    project = (
        os.getenv("LANGSMITH_PROJECT")
        or os.getenv("LANGCHAIN_PROJECT")
        or DEFAULT_PROJECT
    )
    os.environ.setdefault("LANGSMITH_PROJECT", project)
    os.environ.setdefault("LANGCHAIN_PROJECT", project)

    # This repository's .env also defines LANGSMITH_AGENT_ID /
    # LANGSMITH_AGENT_ENVIRONMENT for a separate agent deployment. The LangSmith
    # SDK refuses to resolve a project and an agent address at the same time, so
    # this service deliberately chooses project-scoped tracing for the agent
    # graph. The variables are removed from this process only, never from .env.
    if os.getenv("LANGSMITH_PROJECT") and (
        os.getenv("LANGSMITH_AGENT_ID")
        or os.getenv("LANGSMITH_AGENT_ENVIRONMENT")
    ):
        os.environ.pop("LANGSMITH_AGENT_ID", None)
        os.environ.pop("LANGSMITH_AGENT_ENVIRONMENT", None)

    if _as_bool(os.getenv("LANGSMITH_TRACING_V2")):
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")

    return tracing_enabled()


def tracing_enabled() -> bool:
    return _as_bool(os.getenv("LANGSMITH_TRACING")) or _as_bool(
        os.getenv("LANGCHAIN_TRACING_V2")
    )


def build_run_config(
    *, run_id: str, thread_id: str, tags: list[str] | None = None
) -> dict[str, Any]:
    """Build the run configuration, keeping execution metadata out of state."""

    return {
        "configurable": {"thread_id": thread_id},
        "run_name": "nexova_support_agent_query",
        "tags": ["support-agent", *(tags or [])],
        "metadata": {"agent_run_id": run_id, "thread_id": thread_id},
    }


def _sanitize_incident_query(value: Any) -> Any:
    """Keep only the identifier and supported filters (no credentials)."""

    if not isinstance(value, dict):
        return value
    filters = {
        key: value[key]
        for key in _FILTER_KEYS
        if value.get(key)
    }
    return {"incident_id": value.get("incident_id"), "filters": filters}


def _sanitize_records(records: Any) -> list[dict[str, Any]]:
    safe: list[dict[str, Any]] = []
    for record in records or []:
        if isinstance(record, dict):
            safe.append({key: record.get(key) for key in INCIDENT_SAFE_RECORD_FIELDS})
    return safe


def _sanitize_tool_result(value: Any) -> Any:
    """Project tool results to safe fields; never export title/description."""

    if not isinstance(value, dict):
        return value
    records = list(value.get("records") or [])
    return {
        "outcome": value.get("outcome"),
        "count": value.get("count", len(records)),
        "records": _sanitize_records(records),
        "error": value.get("error"),
    }


def _sanitize_inventory_query(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    return {
        key: value.get(key)
        for key in ("product_id", "name", "sku", "category", "office")
    }


def _sanitize_inventory_result(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    records = list(value.get("records") or [])
    safe_records = [
        {key: record.get(key) for key in INVENTORY_SAFE_RECORD_FIELDS}
        for record in records
        if isinstance(record, dict)
    ]
    return {
        "outcome": value.get("outcome"),
        "count": value.get("count", len(records)),
        "records": safe_records,
        "error": value.get("error"),
    }


def _sanitize_update(update: dict[str, Any]) -> dict[str, Any]:
    """Keep safe trace fields only; never export raw retrieved chunk text."""

    clean = {key: update[key] for key in _TRACE_UPDATE_KEYS if key in update}
    context = update.get("context")
    if context is not None:
        documents = sorted(
            {
                str(chunk.get("source_document"))
                for chunk in context
                if isinstance(chunk, dict) and chunk.get("source_document")
            }
        )
        clean["context_count"] = len(context)
        clean["source_documents"] = documents
    if "source_plan" in update:
        clean["source_plan"] = list(update.get("source_plan") or [])
    if "incident_query" in update:
        clean["incident_query"] = _sanitize_incident_query(update["incident_query"])
    if "inventory_query" in update:
        clean["inventory_query"] = _sanitize_inventory_query(
            update["inventory_query"]
        )
    if "tool_result" in update:
        clean["tool_result"] = _sanitize_tool_result(update["tool_result"])
    if "inventory_result" in update:
        clean["inventory_result"] = _sanitize_inventory_result(
            update["inventory_result"]
        )
    if "sources" in update:
        clean["sources"] = list(update.get("sources") or [])
    if "memory_context" in update:
        clean["memory_facts"] = [
            {
                "fact_id": fact.get("fact_id"),
                "kind": fact.get("kind"),
                "business_line": fact.get("business_line"),
                "text": fact.get("text"),
            }
            for fact in (update.get("memory_context") or [])
            if isinstance(fact, dict)
        ]
    return clean


@dataclass(frozen=True)
class TraceResult:
    run_id: str
    thread_id: str
    outcome: str
    answer: str
    trace: dict[str, Any]
    conversation_id: str | None = None
    memory_proposal: dict[str, Any] | None = None
    memory_decision: dict[str, Any] | None = None

    def save(self, path: str | Path) -> Path:
        return write_trace_json(self.trace, path)


def run_graph(
    graph: Any,
    question: str,
    *,
    conversation_id: str | None = None,
    user_id: str | None = None,
    thread_id: str | None = None,
    tags: list[str] | None = None,
) -> TraceResult:
    """Execute the compiled graph and return the answer plus its trace."""

    configure_langsmith()

    run_id = str(uuid.uuid4())
    thread_id = thread_id or run_id
    started_at = _utc_now()
    config = build_run_config(run_id=run_id, thread_id=thread_id, tags=tags)

    initial_state: dict[str, Any] = {"question": question, "run_id": run_id}
    if conversation_id:
        initial_state["conversation_id"] = conversation_id
    if user_id:
        initial_state["user_id"] = user_id

    events: list[dict[str, Any]] = []
    raw_state: dict[str, Any] = {}
    failure: str | None = None

    try:
        for chunk in graph.stream(
            initial_state,
            config=config,
            stream_mode="updates",
        ):
            for node_name, update in (chunk or {}).items():
                update = update or {}
                raw_state.update(update)
                events.append(
                    {
                        "seq": len(events),
                        "node": node_name,
                        "at": _utc_now(),
                        **_sanitize_update(update),
                    }
                )
    except Exception as error:  # noqa: BLE001 - unexpected graph failure
        failure = f"{type(error).__name__}: {str(error)[:200]}"
        events.append(
            {
                "seq": len(events),
                "node": "<graph>",
                "at": _utc_now(),
                "outcome": OUTCOME_ERROR,
                "error": failure,
            }
        )
        raw_state.setdefault("outcome", OUTCOME_ERROR)
        raw_state.setdefault("error", failure)

    outcome = str(raw_state.get("outcome") or OUTCOME_ERROR)
    answer = str(raw_state.get("answer") or "")

    trace = {
        "trace_version": TRACE_SCHEMA_VERSION,
        "run_id": run_id,
        "thread_id": thread_id,
        "conversation_id": conversation_id,
        "question": question,
        "started_at": started_at,
        "finished_at": _utc_now(),
        "outcome": outcome,
        "answer": answer,
        "error": raw_state.get("error"),
        "failed_node": raw_state.get("failed_node"),
        "route": raw_state.get("route"),
        "source_plan": list(raw_state.get("source_plan") or []),
        "sources": list(raw_state.get("sources") or []),
        "incident_query": _sanitize_incident_query(
            raw_state.get("incident_query")
        ),
        "inventory_query": _sanitize_inventory_query(
            raw_state.get("inventory_query")
        ),
        "tool_result": _sanitize_tool_result(raw_state.get("tool_result")),
        "inventory_result": _sanitize_inventory_result(
            raw_state.get("inventory_result")
        ),
        "memory_decision": raw_state.get("memory_decision"),
        "memory_proposal": raw_state.get("memory_proposal"),
        "guardrails": {
            "scope": raw_state.get("guard_scope"),
            "action": raw_state.get("guard_action"),
            "failure_type": raw_state.get("guard_failure_type"),
            "reason": raw_state.get("guard_reason"),
            "redirect_required": bool(raw_state.get("redirect_required")),
            "output_action": raw_state.get("output_guard_action"),
            "output_failure_type": raw_state.get("output_guard_failure_type"),
            "output_reason": raw_state.get("output_guard_reason"),
            "content_findings": list(raw_state.get("content_findings") or []),
        },
        "memory_facts": [
            {
                "fact_id": fact.get("fact_id"),
                "kind": fact.get("kind"),
                "business_line": fact.get("business_line"),
                "text": fact.get("text"),
            }
            for fact in (raw_state.get("memory_context") or [])
            if isinstance(fact, dict)
        ],
        "events": events,
        "langsmith": {
            "tracing_enabled": tracing_enabled(),
            "project": os.getenv("LANGSMITH_PROJECT") or DEFAULT_PROJECT,
        },
    }

    return TraceResult(
        run_id=run_id,
        thread_id=thread_id,
        outcome=outcome,
        answer=answer,
        trace=trace,
        conversation_id=conversation_id,
        memory_proposal=raw_state.get("memory_proposal"),
        memory_decision=raw_state.get("memory_decision"),
    )


def write_trace_json(trace: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(trace, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return target


def read_trace_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def evidence_dir() -> Path:
    configured = os.getenv("AGENT_TRACE_EXPORT_DIR")
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            path = _REPO_ROOT / path
        return path
    return _EVIDENCE_DIR


def find_langsmith_runs(agent_run_id: str) -> list[Any]:
    """Look up LangSmith runs by our application run id (network call)."""

    configure_langsmith()
    from langsmith import Client

    project = os.getenv("LANGSMITH_PROJECT") or DEFAULT_PROJECT
    client = Client()
    return list(
        client.list_runs(
            project_name=project,
            filter=f'eq(metadata.agent_run_id, "{agent_run_id}")',
        )
    )
