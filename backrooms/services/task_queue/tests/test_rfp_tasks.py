"""Celery wiring tests for the RFP intake task (eager mode)."""

from __future__ import annotations

import pytest

from services.task_queue.rfp_tasks import (
    TASK_NAME,
    TASK_SOFT_TIME_LIMIT,
    TASK_TIME_LIMIT,
    process_rfp_intake,
)


def test_task_delegates_to_the_runner(monkeypatch):
    calls: list[str] = []

    import services.rfp.runner as runner

    def fake_run(ticket_id):
        calls.append(ticket_id)
        return {"ticket_id": ticket_id, "status": "intake_complete"}

    monkeypatch.setattr(runner, "run_intake", fake_run)
    result = process_rfp_intake.apply(args=["ticket-1"]).get()
    assert result == {"ticket_id": "ticket-1", "status": "intake_complete"}
    assert calls == ["ticket-1"]


def test_task_metadata_and_limits():
    assert process_rfp_intake.name == TASK_NAME
    assert process_rfp_intake.time_limit == TASK_TIME_LIMIT
    assert process_rfp_intake.soft_time_limit == TASK_SOFT_TIME_LIMIT


def test_task_failure_propagates(monkeypatch):
    import services.rfp.runner as runner

    def boom(ticket_id):
        raise RuntimeError("worker exploded")

    monkeypatch.setattr(runner, "run_intake", boom)
    with pytest.raises(RuntimeError):
        process_rfp_intake.apply(args=["ticket-2"]).get()
