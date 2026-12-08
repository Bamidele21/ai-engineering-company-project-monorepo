"""Runtime settings for the RFP response-generation pipeline.

Pure standard library and call-time env reads, matching ``rfp_intake.settings``.
LLM model/timeout settings are shared with Part 1 so the Celery worker needs no
new credentials or model configuration.
"""

from __future__ import annotations

import os

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_MAX_RUNNER_ATTEMPTS = 3
DEFAULT_STALE_AFTER_MINUTES = 30
DEFAULT_DEADLINE_SECONDS = 1_500
DEFAULT_MAX_CONCURRENCY = 3
DEFAULT_KB_TOP_K = 4
DEFAULT_KB_MIN_SCORE = 0.35
DEFAULT_MIN_WORDS = 80
DEFAULT_MAX_SENTENCE_WORDS = 25
DEFAULT_MIN_FLESCH = 40.0
DEFAULT_MAX_GRADE = 14.0
DEFAULT_MAX_FEEDBACK_CHARS = 2_000
DEFAULT_MAX_PROMPT_REFERENCE_CHARS = 4_000


def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int | None = None) -> int:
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


def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def _env_bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off", "disabled"}


def max_attempts() -> int:
    """Total generation attempts per section (1 initial + N-1 retries)."""

    return _env_int("RFP_RESPONSE_MAX_ITERATIONS", DEFAULT_MAX_ATTEMPTS, minimum=1, maximum=6)


def max_runner_attempts() -> int:
    """How many times a redelivered Celery message may restart a run."""

    return _env_int(
        "RFP_RESPONSE_MAX_RUNNER_ATTEMPTS", DEFAULT_MAX_RUNNER_ATTEMPTS, minimum=1
    )


def response_auto_start() -> bool:
    return _env_bool("RFP_RESPONSE_AUTO_START", True)


def response_stale_after_minutes() -> int:
    return _env_int(
        "RFP_RESPONSE_STALE_AFTER_MINUTES", DEFAULT_STALE_AFTER_MINUTES, minimum=1
    )


def deadline_seconds() -> int:
    return _env_int("RFP_RESPONSE_DEADLINE_SECONDS", DEFAULT_DEADLINE_SECONDS, minimum=60)


def max_concurrency() -> int:
    return _env_int("RFP_RESPONSE_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY, minimum=1, maximum=8)


def kb_enabled() -> bool:
    return _env_bool("RFP_RESPONSE_KB_ENABLED", True)


def kb_top_k() -> int:
    return _env_int("RFP_RESPONSE_KB_TOP_K", DEFAULT_KB_TOP_K, minimum=1, maximum=10)


def kb_min_score() -> float:
    default = _env_float("RAG_MIN_SCORE", DEFAULT_KB_MIN_SCORE)
    return _env_float("RFP_RESPONSE_KB_MIN_SCORE", default, minimum=-1.0)


def min_words() -> int:
    return _env_int("RFP_RESPONSE_MIN_WORDS", DEFAULT_MIN_WORDS, minimum=20)


def max_sentence_words() -> int:
    return _env_int(
        "RFP_RESPONSE_MAX_SENTENCE_WORDS", DEFAULT_MAX_SENTENCE_WORDS, minimum=8
    )


def min_flesch_reading_ease() -> float:
    return _env_float("RFP_RESPONSE_MIN_FLESCH", DEFAULT_MIN_FLESCH, minimum=0.0)


def max_flesch_kincaid_grade() -> float:
    return _env_float("RFP_RESPONSE_MAX_GRADE", DEFAULT_MAX_GRADE, minimum=1.0)


def max_feedback_chars() -> int:
    return _env_int(
        "RFP_RESPONSE_MAX_FEEDBACK_CHARS", DEFAULT_MAX_FEEDBACK_CHARS, minimum=200
    )


def max_reference_chars() -> int:
    return _env_int(
        "RFP_RESPONSE_MAX_REFERENCE_CHARS",
        DEFAULT_MAX_PROMPT_REFERENCE_CHARS,
        minimum=500,
    )


def client_denylist() -> tuple[str, ...]:
    """Configured current-client names that may never be used as references."""

    raw = (
        os.getenv("RFP_RESPONSE_CLIENT_DENYLIST")
        or os.getenv("RFP_CURRENT_CLIENT_NAMES")
        or ""
    )
    names = []
    for part in raw.split(","):
        name = " ".join(part.split()).strip()
        if name and name.lower() not in {item.lower() for item in names}:
            names.append(name)
    return tuple(names)


__all__ = [
    "client_denylist",
    "deadline_seconds",
    "kb_enabled",
    "kb_min_score",
    "kb_top_k",
    "max_attempts",
    "max_concurrency",
    "max_feedback_chars",
    "max_flesch_kincaid_grade",
    "max_reference_chars",
    "max_runner_attempts",
    "max_sentence_words",
    "min_flesch_reading_ease",
    "min_words",
    "response_auto_start",
    "response_stale_after_minutes",
]
