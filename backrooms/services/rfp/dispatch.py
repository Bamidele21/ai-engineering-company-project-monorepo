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


def enqueue_approval(run_id: str) -> None:
    from services.task_queue.rfp_tasks import run_rfp_approval

    run_rfp_approval.apply_async(args=[run_id], task_id=f"approval-{run_id}")


def enqueue_approval_resume(run_id: str, task_id: str) -> None:
    from services.task_queue.rfp_tasks import resume_rfp_approval

    resume_rfp_approval.apply_async(
        args=[run_id, task_id], task_id=f"approval-resume-{task_id}"
    )
