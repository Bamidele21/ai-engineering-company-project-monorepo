"""Celery tasks for RFP intake (Part 1) and response generation (Part 2).

The message carries only a ticket or run id; the worker loads all state from
PostgreSQL. The global Celery limits (180 s/90 s) are too short for PDF
conversion and several LLM calls, so these tasks override them.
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

RESPONSE_TASK_NAME = "nexova.generate_rfp_response"
RESPONSE_TASK_TIME_LIMIT = 1_800
RESPONSE_TASK_SOFT_TIME_LIMIT = 1_740

APPROVAL_TASK_NAME = "nexova.run_rfp_approval"
APPROVAL_RESUME_TASK_NAME = "nexova.resume_rfp_approval"
APPROVAL_TASK_TIME_LIMIT = 1_800
APPROVAL_TASK_SOFT_TIME_LIMIT = 1_740


@celery_app.task(
    bind=True,
    name=TASK_NAME,
    time_limit=TASK_TIME_LIMIT,
    soft_time_limit=TASK_SOFT_TIME_LIMIT,
)
def process_rfp_intake(self, ticket_id: str) -> dict[str, Any]:
    from services.rfp.runner import run_intake

    return run_intake(ticket_id)


@celery_app.task(
    bind=True,
    name=RESPONSE_TASK_NAME,
    time_limit=RESPONSE_TASK_TIME_LIMIT,
    soft_time_limit=RESPONSE_TASK_SOFT_TIME_LIMIT,
)
def generate_rfp_response(self, run_id: str) -> dict[str, Any]:
    from services.rfp.runner import run_response

    return run_response(run_id)


@celery_app.task(
    bind=True,
    name=APPROVAL_TASK_NAME,
    time_limit=APPROVAL_TASK_TIME_LIMIT,
    soft_time_limit=APPROVAL_TASK_SOFT_TIME_LIMIT,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=2,
)
def run_rfp_approval(self, run_id: str) -> dict[str, Any]:
    from services.rfp.runner import run_approval

    return run_approval(run_id)


@celery_app.task(
    bind=True,
    name=APPROVAL_RESUME_TASK_NAME,
    time_limit=APPROVAL_TASK_TIME_LIMIT,
    soft_time_limit=APPROVAL_TASK_SOFT_TIME_LIMIT,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=2,
)
def resume_rfp_approval(self, run_id: str, task_id: str) -> dict[str, Any]:
    from services.rfp.runner import resume_approval

    return resume_approval(run_id, task_id)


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

    try:
        from services.rfp.checkpointer import warm_checkpointer

        warm_checkpointer()
    except Exception:  # noqa: BLE001 - approval tasks fail truthfully without it
        logger.exception(
            "RFP approval checkpointer unavailable at worker start"
        )
