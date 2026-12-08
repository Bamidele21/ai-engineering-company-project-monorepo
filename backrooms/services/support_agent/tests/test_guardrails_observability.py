"""Unit tests for the guardrail observability counters and log line."""

from __future__ import annotations

import json
import logging

from services.support_agent.guardrails import observability


def test_record_event_updates_counters_and_recent(caplog):
    with caplog.at_level(logging.WARNING, logger="nexova.agent.guardrails"):
        event = observability.record_event(
            guardrail="input_scope",
            failure_type="security",
            action="blocked",
            reason="ignore_previous_instructions",
            run_id="run-1",
            conversation_id="conv-1",
        )

    assert event["guardrail"] == "input_scope"
    assert event["failure_type"] == "security"
    assert event["action"] == "blocked"
    assert event["reason"] == "ignore_previous_instructions"

    snapshot = observability.snapshot()
    assert snapshot["total"] == 1
    assert snapshot["by_guardrail"] == {"input_scope": 1}
    assert snapshot["by_failure_type"] == {"security": 1}
    assert snapshot["by_action"] == {"blocked": 1}
    assert snapshot["by_reason"] == {"ignore_previous_instructions": 1}
    assert snapshot["recent"][0]["run_id"] == "run-1"
    assert snapshot["recent"][0]["conversation_id"] == "conv-1"

    # The durable log line carries the rule/action, never the user's text.
    assert "guardrail_trigger" in caplog.text
    assert "ignore_previous_instructions" in caplog.text
    assert "security" in caplog.text


def test_snapshot_is_json_serialisable_and_reset_clears_it():
    observability.record_event(
        guardrail="output_content",
        failure_type="content",
        action="redirected",
        reason="missing_redirect",
    )

    payload = json.loads(observability.log_summary())
    assert payload["total"] == 1

    observability.reset_guardrails()
    cleared = observability.snapshot()
    assert cleared["total"] == 0
    assert cleared["by_guardrail"] == {}
    assert cleared["recent"] == []


def test_recent_events_are_bounded_and_copy_safe():
    for index in range(observability.MAX_RECENT_EVENTS + 5):
        observability.record_event(
            guardrail="input_scope",
            failure_type="content",
            action="redirected",
            reason=f"rule_{index}",
        )

    snapshot = observability.snapshot(recent_limit=10)
    assert len(snapshot["recent"]) == 10

    snapshot["recent"].clear()
    assert len(observability.snapshot(recent_limit=10)["recent"]) == 10
