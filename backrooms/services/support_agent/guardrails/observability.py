"""Per-trigger guardrail logging and a session summary.

Every block, redirect, or sanitisation is recorded once with the failure type
(``structural``/``content``/``security``) and the deciding rule. The log line
never contains the user's message; it carries only the rule, action, failure
type, and opaque run/conversation identifiers.

``snapshot()`` powers ``GET /agent/guardrails/summary`` so a test session can
show how often each guardrail fired.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("nexova.agent.guardrails")

MAX_RECENT_EVENTS = 500
DEFAULT_RECENT_LIMIT = 20

_LOCK = threading.Lock()
_COUNTERS: dict[str, Counter[str]] = {
    "guardrail": Counter(),
    "failure_type": Counter(),
    "action": Counter(),
    "reason": Counter(),
}
_RECENT: list[dict[str, Any]] = []
_SESSION_STARTED_AT = datetime.now(timezone.utc).isoformat()
_TOTAL = 0


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_event(
    *,
    guardrail: str,
    failure_type: str,
    action: str,
    reason: str = "",
    run_id: str = "",
    conversation_id: str = "",
) -> dict[str, Any]:
    """Record one guardrail trigger and emit a structured warning log."""

    global _TOTAL
    event = {
        "guardrail": guardrail,
        "failure_type": failure_type,
        "action": action,
        "reason": reason,
        "run_id": run_id or "",
        "conversation_id": conversation_id or "",
        "at": _utc_now(),
    }
    with _LOCK:
        _TOTAL += 1
        _COUNTERS["guardrail"][guardrail] += 1
        _COUNTERS["failure_type"][failure_type] += 1
        _COUNTERS["action"][action] += 1
        _COUNTERS["reason"][reason or "unknown"] += 1
        _RECENT.append(event)
        if len(_RECENT) > MAX_RECENT_EVENTS:
            del _RECENT[: len(_RECENT) - MAX_RECENT_EVENTS]

    logger.warning(
        "guardrail_trigger guardrail=%s failure_type=%s action=%s reason=%s "
        "run_id=%s conversation_id=%s",
        guardrail,
        failure_type,
        action,
        reason or "unknown",
        run_id or "-",
        conversation_id or "-",
    )
    return event


def snapshot(*, recent_limit: int = DEFAULT_RECENT_LIMIT) -> dict[str, Any]:
    """Return counters for the current process/session plus recent events."""

    with _LOCK:
        total = _TOTAL
        by_guardrail = dict(_COUNTERS["guardrail"])
        by_failure_type = dict(_COUNTERS["failure_type"])
        by_action = dict(_COUNTERS["action"])
        by_reason = dict(_COUNTERS["reason"])
        recent = [dict(event) for event in _RECENT[-recent_limit:]]

    return {
        "session_started_at": _SESSION_STARTED_AT,
        "generated_at": _utc_now(),
        "total": total,
        "by_guardrail": by_guardrail,
        "by_failure_type": by_failure_type,
        "by_action": by_action,
        "by_reason": by_reason,
        "recent": recent,
    }


def log_summary() -> str:
    """Return the summary as compact JSON (useful for a CLI/echo command)."""

    return json.dumps(snapshot(), ensure_ascii=False, indent=2)


def reset_guardrails() -> None:
    """Clear session counters (tests and a new measurement session)."""

    global _TOTAL
    with _LOCK:
        _TOTAL = 0
        for counter in _COUNTERS.values():
            counter.clear()
        _RECENT.clear()


__all__ = [
    "MAX_RECENT_EVENTS",
    "log_summary",
    "record_event",
    "reset_guardrails",
    "snapshot",
]
