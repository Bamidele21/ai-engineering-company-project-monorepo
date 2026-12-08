"""Progress events emitted by the DB-free approval pipeline.

The backend runner injects a callback that persists phases/tasks. Progress
failures are logged and ignored: final persistence is authoritative.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger("nexova.rfp.approval.progress")

EVENT_APPROVAL_STARTED = "approval_started"
EVENT_ARBITRATION_COMPLETED = "arbitration_completed"
EVENT_APPROVAL_REQUESTED = "approval_requested"
EVENT_DECISION_RECEIVED = "decision_received"
EVENT_SECTION_REVISED = "section_revised"
EVENT_APPROVAL_COMPLETED = "approval_completed"
EVENT_FINAL_DOCUMENT_GENERATED = "final_document_generated"
EVENT_APPROVAL_FAILED = "approval_failed"

ProgressCallback = Callable[[dict[str, Any]], None]


def emit(progress: ProgressCallback | None, event: dict[str, Any]) -> None:
    if progress is None:
        return
    try:
        progress(dict(event))
    except Exception:  # noqa: BLE001 - progress must not break the flow
        logger.exception(
            "RFP approval progress sink failed for event=%s", event.get("type")
        )


__all__ = [
    "EVENT_APPROVAL_COMPLETED",
    "EVENT_APPROVAL_FAILED",
    "EVENT_APPROVAL_REQUESTED",
    "EVENT_APPROVAL_STARTED",
    "EVENT_ARBITRATION_COMPLETED",
    "EVENT_DECISION_RECEIVED",
    "EVENT_FINAL_DOCUMENT_GENERATED",
    "EVENT_SECTION_REVISED",
    "ProgressCallback",
    "emit",
]
