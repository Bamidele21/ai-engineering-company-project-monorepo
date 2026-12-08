"""Progress events emitted by the DB-free pipeline.

The backend runner injects a callback that persists drafts/evaluations and moves
the ticket between ``drafting`` and ``under_evaluation``. Progress failures are
logged and ignored: final persistence is authoritative and must succeed.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger("nexova.rfp.response.progress")

EVENT_RESPONSE_STARTED = "response_started"
EVENT_SECTION_DRAFTED = "section_drafted"
EVENT_EVALUATION_STARTED = "evaluation_started"
EVENT_SECTION_EVALUATED = "section_evaluated"
EVENT_SECTION_RETRY = "section_retry"
EVENT_RESPONSE_COMPLETED = "response_completed"

ProgressCallback = Callable[[dict[str, Any]], None]


def emit(progress: ProgressCallback | None, event: dict[str, Any]) -> None:
    if progress is None:
        return
    try:
        progress(dict(event))
    except Exception:  # noqa: BLE001 - progress must not break generation
        logger.exception("RFP response progress sink failed for event=%s", event.get("type"))


__all__ = [
    "EVENT_EVALUATION_STARTED",
    "EVENT_RESPONSE_COMPLETED",
    "EVENT_RESPONSE_STARTED",
    "EVENT_SECTION_DRAFTED",
    "EVENT_SECTION_EVALUATED",
    "EVENT_SECTION_RETRY",
    "ProgressCallback",
    "emit",
]
