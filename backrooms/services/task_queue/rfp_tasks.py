"""Celery task for RFP intake (Milestone 9, Part 1).

The message carries only the ticket id; the worker loads the staged PDF path
and metadata from PostgreSQL. The global Celery limits (180 s/90 s) are too
short for PDF conversion plus several LLM calls, so this task overrides them.
"""

from __future__ import annotations

import logging
from typing import Any

from celery import signals

from .celery_app import celery_app

logger = logging.getLogger("nexova.tasks.rfp")

TASK_NAME = "nexova.process_rfp_intake"
TASK_TIME_LIMIT = 900
TASK_SOFT_TIME_LIMIT = 840


@celery_app.task(
    bind=True,
    name=TASK_NAME,
    time_limit=TASK_TIME_LIMIT,
    soft_time_limit=TASK_SOFT_TIME_LIMIT,
)
def process_rfp_intake(self, ticket_id: str) -> dict[str, Any]:
    from services.rfp.runner import run_intake

    return run_intake(ticket_id)


@signals.worker_process_init.connect
def ensure_rfp_schema_on_worker_init(*args: Any, **kwargs: Any) -> None:
    """Create the RFP tables even if this worker starts before the API."""

    try:
        from services.rfp.storage import ensure_rfp_schema

        ensure_rfp_schema()
    except Exception:  # noqa: BLE001 - the worker must still start without a DB
        logger.exception(
            "RFP schema unavailable at worker start; tasks will fail truthfully"
        )
