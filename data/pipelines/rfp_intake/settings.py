"""Runtime settings for the RFP intake pipeline.

Pure standard library: no env is read at import time, so tests can monkeypatch
``os.environ`` and the backend can import these helpers without pulling in the
agent stack.
"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[2]

DEFAULT_RAW_DIR = "data/raw"
DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_MARKDOWN_CHARS = 60_000
DEFAULT_STALE_AFTER_MINUTES = 20
DEFAULT_LLM_TIMEOUT_SECONDS = 150
DEFAULT_EXTRACT_CHARS = 8_000


def repo_root() -> Path:
    return REPO_ROOT


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def raw_dir() -> Path:
    """Directory that holds uploaded PDFs and converted Markdown."""

    raw = (os.getenv("RFP_RAW_DIR") or DEFAULT_RAW_DIR).strip()
    path = Path(raw or DEFAULT_RAW_DIR)
    return path if path.is_absolute() else REPO_ROOT / path


def ticket_dir(ticket_id: str) -> Path:
    return raw_dir() / "rfp" / ticket_id


def relative_to_repo(path: Path) -> str:
    """Store portable paths (relative to the repo root) in the database."""

    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(resolved)


def resolve_stored_path(stored: str) -> Path:
    path = Path(stored)
    return path if path.is_absolute() else REPO_ROOT / path


def max_upload_bytes() -> int:
    return _env_int("RFP_MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES)


def max_markdown_chars() -> int:
    return _env_int("RFP_MAX_MARKDOWN_CHARS", DEFAULT_MAX_MARKDOWN_CHARS)


def stale_after_minutes() -> int:
    return _env_int("RFP_STALE_AFTER_MINUTES", DEFAULT_STALE_AFTER_MINUTES)


def department_extract_chars() -> int:
    return _env_int("RFP_DEPARTMENT_EXTRACT_CHARS", DEFAULT_EXTRACT_CHARS)


def llm_timeout_seconds() -> int:
    return _env_int("RFP_LLM_TIMEOUT_SECONDS", DEFAULT_LLM_TIMEOUT_SECONDS)


def llm_model() -> str:
    return (os.getenv("RFP_LLM_MODEL") or os.getenv("4GEEKS_LLM") or "").strip()


def llm_api_key() -> str:
    return (os.getenv("4GEEKS_API_KEY") or "").strip()


def llm_base_url() -> str:
    return (os.getenv("4GEEKS_BASE_URL") or "https://llm.4geeks.ai").strip().rstrip("/")


def openai_base_url() -> str:
    base = llm_base_url()
    return base if base.endswith("/v1") else f"{base}/v1"
