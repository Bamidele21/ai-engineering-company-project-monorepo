"""Hermetic test bootstrap for the support-agent suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

SERVICES_DIR = Path(__file__).resolve().parents[2]
BACKROOMS_ROOT = SERVICES_DIR.parent
REPO_ROOT = BACKROOMS_ROOT.parent
for candidate in (SERVICES_DIR, BACKROOMS_ROOT, REPO_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

# No SQLite file and no LangSmith network calls during tests.
os.environ["AGENT_CHECKPOINT_DB"] = ""
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"


@pytest.fixture(autouse=True)
def _reset_graph_cache():
    from services.support_agent.checkpoints import close_checkpointer
    from services.support_agent.graph import reset_compiled_graph

    reset_compiled_graph()
    close_checkpointer()
    yield
    reset_compiled_graph()
    close_checkpointer()
