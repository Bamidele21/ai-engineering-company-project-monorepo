"""Progress sink that persists live Part 2 status/drafts/evaluations.

The pipeline is database-free; this adapter is injected by the runner. Each
event uses a short session and is ignored once the run is terminal, so a zombie
worker cannot overwrite a finished result.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from data.pipelines.rfp_response.progress import (
    EVENT_EVALUATION_STARTED,
    EVENT_RESPONSE_COMPLETED,
    EVENT_RESPONSE_STARTED,
    EVENT_SECTION_DRAFTED,
    EVENT_SECTION_EVALUATED,
    EVENT_SECTION_RETRY,
)
from services.rfp import service, storage
from services.rfp.db import session_scope
from services.rfp.status import (
    ACTIVE_RESPONSE_RUN_STATES,
    DRAFTING,
    RESPONSE_RUNNING,
    UNDER_EVALUATION,
    can_transition,
)

logger = logging.getLogger("nexova.rfp.response.progress")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ResponseProgressSink:
    """Callable progress callback bound to one response run."""

    def __init__(self, run_id: uuid.UUID | str) -> None:
        self.run_id = uuid.UUID(str(run_id))
        self._lock = threading.Lock()

    def __call__(self, event: dict[str, Any]) -> None:
        with self._lock:
            try:
                self._handle(event)
            except Exception:  # noqa: BLE001 - progress must not break generation
                logger.exception(
                    "RFP response progress persistence failed for event=%s",
                    event.get("type"),
                )

    def _handle(self, event: dict[str, Any]) -> None:
        with session_scope() as session:
            run = storage.get_response_run(session, self.run_id)
            if run is None or run.state not in ACTIVE_RESPONSE_RUN_STATES:
                return
            ticket = storage.get_ticket(session, run.ticket_id)
            if ticket is None:
                return

            event_type = event.get("type")
            if event_type == EVENT_RESPONSE_STARTED:
                storage.update_response_run(
                    session,
                    run,
                    state=RESPONSE_RUNNING,
                    phase="drafting",
                    started_at=run.started_at or _utcnow(),
                )
                return

            if event_type == EVENT_SECTION_DRAFTED:
                storage.update_section_response(
                    session,
                    ticket.id,
                    str(event.get("department_id") or ""),
                    draft_content=str(event.get("content_markdown") or ""),
                )
                storage.update_response_run(session, run, phase="drafting")
                return

            if event_type == EVENT_EVALUATION_STARTED:
                if can_transition(ticket.status, UNDER_EVALUATION):
                    service.transition_ticket(session, ticket, UNDER_EVALUATION)
                storage.update_response_run(session, run, phase="evaluating")
                return

            if event_type == EVENT_SECTION_EVALUATED:
                evaluation = dict(event.get("evaluation_result") or {})
                stored = {
                    **evaluation,
                    "review_status": event.get("review_status"),
                    "iterations": int(event.get("attempt") or 0),
                    "open_questions": list(event.get("open_questions") or []),
                    "reference_sources": list(
                        event.get("reference_sources") or []
                    ),
                }
                storage.update_section_response(
                    session,
                    ticket.id,
                    str(event.get("department_id") or ""),
                    evaluation_results=stored,
                )
                storage.update_response_run(session, run, phase="evaluating")
                return

            if event_type == EVENT_SECTION_RETRY:
                if can_transition(ticket.status, DRAFTING):
                    service.transition_ticket(session, ticket, DRAFTING)
                storage.update_response_run(session, run, phase="drafting")
                return

            if event_type == EVENT_RESPONSE_COMPLETED:
                storage.update_response_run(session, run, phase="finalizing")


__all__ = ["ResponseProgressSink"]
