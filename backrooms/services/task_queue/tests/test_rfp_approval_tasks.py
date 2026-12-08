"""Celery wiring tests for the Part 3 approval tasks (eager mode)."""

from __future__ import annotations

import pytest

from services.task_queue.rfp_tasks import (
    APPROVAL_RESUME_TASK_NAME,
    APPROVAL_TASK_NAME,
    APPROVAL_TASK_SOFT_TIME_LIMIT,
    APPROVAL_TASK_TIME_LIMIT,
    resume_rfp_approval,
    run_rfp_approval,
)


def test_approval_task_delegates_to_the_runner(monkeypatch):
    calls: list[str] = []

    import services.rfp.runner as runner

    def fake_run(run_id):
        calls.append(run_id)
        return {"run_id": run_id, "status": "waiting_for_approval"}

    monkeypatch.setattr(runner, "run_approval", fake_run)
    result = run_rfp_approval.apply(args=["run-1"]).get()
    assert result == {"run_id": "run-1", "status": "waiting_for_approval"}
    assert calls == ["run-1"]


def test_resume_task_delegates_to_the_runner(monkeypatch):
    calls: list[tuple[str, str]] = []

    import services.rfp.runner as runner

    def fake_resume(run_id, task_id):
        calls.append((run_id, task_id))
        return {"run_id": run_id, "task_id": task_id, "status": "done"}

    monkeypatch.setattr(runner, "resume_approval", fake_resume)
    result = resume_rfp_approval.apply(args=["run-1", "task-1"]).get()
    assert result == {"run_id": "run-1", "task_id": "task-1", "status": "done"}
    assert calls == [("run-1", "task-1")]


def test_approval_task_metadata_and_limits():
    assert run_rfp_approval.name == APPROVAL_TASK_NAME
    assert resume_rfp_approval.name == APPROVAL_RESUME_TASK_NAME
    assert run_rfp_approval.time_limit == APPROVAL_TASK_TIME_LIMIT
    assert run_rfp_approval.soft_time_limit == APPROVAL_TASK_SOFT_TIME_LIMIT
    assert APPROVAL_TASK_TIME_LIMIT > APPROVAL_TASK_SOFT_TIME_LIMIT


def test_resume_task_failure_schedules_a_retry(monkeypatch):
    from celery.exceptions import Retry

    import services.rfp.runner as runner

    def boom(run_id, task_id):
        raise RuntimeError("approval worker exploded")

    monkeypatch.setattr(runner, "resume_approval", boom)
    with pytest.raises(Retry):
        resume_rfp_approval.apply(args=["run-2", "task-2"]).get()
