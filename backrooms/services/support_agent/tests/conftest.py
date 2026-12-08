"""Hermetic test bootstrap for the support-agent suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

SERVICES_DIR = Path(__file__).resolve().parents[2]
BACKROOMS_ROOT = SERVICES_DIR.parent
REPO_ROOT = BACKROOMS_ROOT.parent
INVENTORY_ROOT = SERVICES_DIR / "Inventory-API"
for candidate in (SERVICES_DIR, BACKROOMS_ROOT, REPO_ROOT, INVENTORY_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

# No SQLite file and no LangSmith network calls during tests. Routing uses the
# deterministic heuristic unless a test explicitly opts into the LLM path.
os.environ["AGENT_CHECKPOINT_DB"] = ""
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["AGENT_ROUTING_LLM_DISABLED"] = "1"
# Memory is hermetic: in-process store, no self-eval model calls.
os.environ["MEMORY_BACKEND"] = "memory"
os.environ["AGENT_MEMORY_LLM_DISABLED"] = "1"
# General/casual answers use the deterministic fallback; no live model calls.
os.environ["AGENT_GENERAL_LLM_DISABLED"] = "1"


@pytest.fixture(autouse=True)
def _reset_graph_cache():
    from services.support_agent import streaming
    from services.support_agent.chat.hub import reset_chat_hub
    from services.support_agent.chat.runner import reset_chat_runner
    from services.support_agent.checkpoints import close_checkpointer
    from services.support_agent.graph import reset_compiled_graph
    from services.support_agent.guardrails.observability import reset_guardrails
    from services.support_agent.memory.store import reset_memory_store

    reset_chat_runner()
    reset_chat_hub()
    streaming.reset_token_sinks()
    reset_compiled_graph()
    close_checkpointer()
    reset_memory_store()
    reset_guardrails()
    yield
    reset_chat_runner()
    reset_chat_hub()
    streaming.reset_token_sinks()
    reset_compiled_graph()
    close_checkpointer()
    reset_memory_store()
    reset_guardrails()
