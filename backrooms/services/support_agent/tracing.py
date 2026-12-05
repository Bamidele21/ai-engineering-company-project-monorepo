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

TRACE_SCHEMA_VERSION = 1
DEFAULT_PROJECT = "nexova-support-agent"
DEFAULT_ENDPOINT = "https://api.smith.langchain.com"

_SERVICES_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _SERVICES_DIR.parent.parent
_EVIDENCE_DIR = _REPO_ROOT / "docs" / "langgraph" / "evidence"

_TRACE_UPDATE_KEYS = (
    "question",
    "outcome",
    "answer",
    "error",
    "failed_node",
)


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
    return clean


@dataclass(frozen=True)
class TraceResult:
    run_id: str
    thread_id: str
    outcome: str
    answer: str
    trace: dict[str, Any]

    def save(self, path: str | Path) -> Path:
        return write_trace_json(self.trace, path)


def run_graph(
    graph: Any,
    question: str,
    *,
    thread_id: str | None = None,
    tags: list[str] | None = None,
) -> TraceResult:
    """Execute the compiled graph and return the answer plus its trace."""

    configure_langsmith()

    run_id = str(uuid.uuid4())
    thread_id = thread_id or run_id
    started_at = _utc_now()
    config = build_run_config(run_id=run_id, thread_id=thread_id, tags=tags)

    events: list[dict[str, Any]] = []
    raw_state: dict[str, Any] = {}
    failure: str | None = None

    try:
        for chunk in graph.stream(
            {"question": question},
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
        "question": question,
        "started_at": started_at,
        "finished_at": _utc_now(),
        "outcome": outcome,
        "answer": answer,
        "error": raw_state.get("error"),
        "failed_node": raw_state.get("failed_node"),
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
