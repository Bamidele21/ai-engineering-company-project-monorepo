"""Celery dispatch boundary for RFP intake.

The task module is imported lazily so the FastAPI process never loads the agent
pipeline, MarkItDown, or the LLM stack just to enqueue one ticket.
"""

from __future__ import annotations


def enqueue_intake(ticket_id: str) -> None:
    from services.task_queue.rfp_tasks import process_rfp_intake

    process_rfp_intake.apply_async(args=[ticket_id], task_id=ticket_id)
