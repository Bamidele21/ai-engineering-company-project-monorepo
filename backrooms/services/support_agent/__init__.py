"""Nexova support agent: an explicit, checkpointed LangGraph flow over the RAG.

The graph reuses the existing retrieval/generation functions in
``data.pipelines.rag`` as separate single-responsibility nodes. It adds a thin
HTTP endpoint, durable SQLite checkpoints, and LangSmith-backed tracing.
"""

from __future__ import annotations

import sys
from pathlib import Path

# The service lives at backrooms/services/support_agent, while the RAG pipeline
# lives at the repository root. Make both import roots available no matter how
# this package is loaded (app entrypoint, pytest, or ``python -m``).
_SERVICES_DIR = Path(__file__).resolve().parents[1]
_BACKROOMS_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _candidate in (_SERVICES_DIR, _BACKROOMS_ROOT, _REPO_ROOT):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))
