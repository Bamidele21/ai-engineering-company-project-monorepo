"""Celery wiring tests for the RFP response task (eager mode)."""

from __future__ import annotations

import pytest

from services.task_queue.rfp_tasks import (
    RESPONSE_TASK_NAME,
    RESPONSE_TASK_SOFT_TIME_LIMIT,
    RESPONSE_TASK_TIME_LIMIT,
    generate_rfp_response,
)


def test_response_task_delegates_to_the_runner(monkeypatch):
    calls: list[str] = []

    import services.rfp.runner as runner

    def fake_run(run_id):
        calls.append(run_id)
        return {"run_id": run_id, "status": "under_evaluation"}

    monkeypatch.setattr(runner, "run_response", fake_run)
    result = generate_rfp_response.apply(args=["run-1"]).get()
    assert result == {"run_id": "run-1", "status": "under_evaluation"}
    assert calls == ["run-1"]


def test_response_task_metadata_and_limits():
    assert generate_rfp_response.name == RESPONSE_TASK_NAME
    assert generate_rfp_response.time_limit == RESPONSE_TASK_TIME_LIMIT
    assert generate_rfp_response.soft_time_limit == RESPONSE_TASK_SOFT_TIME_LIMIT
    assert RESPONSE_TASK_TIME_LIMIT > RESPONSE_TASK_SOFT_TIME_LIMIT


def test_response_task_failure_propagates(monkeypatch):
    import services.rfp.runner as runner

    def boom(run_id):
        raise RuntimeError("response worker exploded")

    monkeypatch.setattr(runner, "run_response", boom)
    with pytest.raises(RuntimeError):
        generate_rfp_response.apply(args=["run-2"]).get()
