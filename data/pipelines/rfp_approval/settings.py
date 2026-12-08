"""Runtime settings for the RFP approval/completion pipeline.

Pure standard library and call-time env reads, matching the Part 1/Part 2
settings modules. The approval graph runs in the Celery worker, so these
settings are read by both the backend runner and the DB-free pipeline.
"""

from __future__ import annotations

import os

DEFAULT_MAX_ITERATIONS = 3
DEFAULT_MAX_RUNNER_ATTEMPTS = 3
DEFAULT_DEADLINE_SECONDS = 1_500
DEFAULT_MAX_CONCURRENCY = 3
DEFAULT_STALE_AFTER_MINUTES = 30
DEFAULT_MAX_FEEDBACK_CHARS = 2_000
DEFAULT_MIN_FEEDBACK_CHARS = 3


def _env_int(
    name: str, default: int, *, minimum: int = 1, maximum: int | None = None
) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError:
            value = default
    value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off", "disabled"}


def max_iterations() -> int:
    """Total approval-driven revisions per section (initial draft excluded)."""

    return _env_int(
        "RFP_APPROVAL_MAX_ITERATIONS", DEFAULT_MAX_ITERATIONS, minimum=1, maximum=6
    )


def max_runner_attempts() -> int:
    """How many times a redelivered Celery message may restart an approval run."""

    return _env_int(
        "RFP_APPROVAL_MAX_RUNNER_ATTEMPTS",
        DEFAULT_MAX_RUNNER_ATTEMPTS,
        minimum=1,
    )


def approval_auto_start() -> bool:
    """Start Part 3 automatically after Part 2 persists its handoff."""

    return _env_bool("RFP_APPROVAL_AUTO_START", True)


def stale_after_minutes() -> int:
    """Stale threshold for a *running* approval job (human waits are not stale)."""

    return _env_int(
        "RFP_APPROVAL_STALE_AFTER_MINUTES", DEFAULT_STALE_AFTER_MINUTES, minimum=1
    )


def deadline_seconds() -> int:
    return _env_int("RFP_APPROVAL_DEADLINE_SECONDS", DEFAULT_DEADLINE_SECONDS, minimum=60)


def max_concurrency() -> int:
    return _env_int(
        "RFP_APPROVAL_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY, minimum=1, maximum=8
    )


def min_feedback_chars() -> int:
    return _env_int(
        "RFP_APPROVAL_MIN_FEEDBACK_CHARS", DEFAULT_MIN_FEEDBACK_CHARS, minimum=1
    )


def max_feedback_chars() -> int:
    return _env_int(
        "RFP_APPROVAL_MAX_FEEDBACK_CHARS",
        DEFAULT_MAX_FEEDBACK_CHARS,
        minimum=200,
    )


def checkpoint_url() -> str:
    """Postgres checkpoint URL; the backend strips the SQLAlchemy driver suffix."""

    return (
        os.getenv("RFP_APPROVAL_CHECKPOINT_URL")
        or os.getenv("DATABASE_URL")
        or os.getenv("SUPABASE_URL")
        or ""
    ).strip()


def checkpointer_mode() -> str:
    """``postgres`` (default) or ``memory`` for tests/offline E2E."""

    mode = (os.getenv("RFP_APPROVAL_CHECKPOINTER") or "").strip().lower()
    if mode in {"memory", "mem", "inmemory"}:
        return "memory"
    if mode in {"postgres", "postgresql", ""}:
        return "memory" if checkpoint_url() in {"", ":memory:"} else "postgres"
    return mode


__all__ = [
    "DEFAULT_DEADLINE_SECONDS",
    "DEFAULT_MAX_CONCURRENCY",
    "DEFAULT_MAX_FEEDBACK_CHARS",
    "DEFAULT_MAX_ITERATIONS",
    "DEFAULT_MAX_RUNNER_ATTEMPTS",
    "DEFAULT_MIN_FEEDBACK_CHARS",
    "DEFAULT_STALE_AFTER_MINUTES",
    "approval_auto_start",
    "checkpoint_url",
    "checkpointer_mode",
    "deadline_seconds",
    "max_concurrency",
    "max_feedback_chars",
    "max_iterations",
    "max_runner_attempts",
    "min_feedback_chars",
    "stale_after_minutes",
]
