"""Celery dispatch boundary for RFP intake and response.

The task modules are imported lazily so the FastAPI process never loads the agent
pipeline, MarkItDown, or the LLM stack just to enqueue work.
"""

from __future__ import annotations


def enqueue_intake(ticket_id: str) -> None:
    from services.task_queue.rfp_tasks import process_rfp_intake

    process_rfp_intake.apply_async(args=[ticket_id], task_id=ticket_id)


def enqueue_response(run_id: str) -> None:
    from services.task_queue.rfp_tasks import generate_rfp_response

    generate_rfp_response.apply_async(args=[run_id], task_id=run_id)
