"""Invocation logging: exactly one credential-free record per call."""

from __future__ import annotations

import json
import logging

import pytest

from nexova_mcp.errors import ErrorCode, ToolError
from nexova_mcp.logging import log_tool_invocation, logged_tool
from tests.helpers import FakeAuth, make_auth_info


def _records(caplog) -> list[dict]:
    return [json.loads(record.message) for record in caplog.records]


@pytest.fixture(autouse=True)
def _propagate(monkeypatch):
    # configure_logging() disables propagation; make caplog see the records.
    from nexova_mcp import logging as logging_module

    monkeypatch.setattr(logging_module.logger, "propagate", True)


def test_log_tool_invocation_shape(caplog):
    with caplog.at_level(logging.INFO, logger="nexova.mcp"):
        log_tool_invocation(
            tool="whoami",
            subject="svc",
            client_id="client",
            scopes=["inventory:read"],
            outcome="ok",
            duration_ms=1.2345,
        )

    records = _records(caplog)
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "tool_invocation"
    assert record["tool"] == "whoami"
    assert record["client_subject"] == "svc"
    assert record["client_id"] == "client"
    assert record["scopes"] == ["inventory:read"]
    assert record["outcome"] == "ok"
    assert isinstance(record["duration_ms"], float)


def test_logged_tool_logs_success_once(caplog):
    auth = FakeAuth(make_auth_info(scopes=("inventory:read",)))

    @logged_tool("query_inventory", required_scopes=("inventory:read",), auth_provider=auth)
    def query_inventory() -> dict:
        return {"ok": True}

    with caplog.at_level(logging.INFO, logger="nexova.mcp"):
        assert query_inventory() == {"ok": True}

    records = _records(caplog)
    assert len(records) == 1
    assert records[0]["tool"] == "query_inventory"
    assert records[0]["outcome"] == "ok"
    assert records[0]["scopes"] == ["inventory:read"]


def test_logged_tool_rejects_missing_scope_and_logs(caplog):
    auth = FakeAuth(make_auth_info(scopes=()))

    @logged_tool(
        "create_incident", required_scopes=("incidents:write",), auth_provider=auth
    )
    def create_incident() -> dict:
        return {"ok": True}

    with caplog.at_level(logging.INFO, logger="nexova.mcp"):
        with pytest.raises(ToolError) as exc:
            create_incident()

    assert exc.value.code is ErrorCode.INSUFFICIENT_SCOPE
    records = _records(caplog)
    assert len(records) == 1
    assert records[0]["outcome"] == "insufficient_scope"
    assert records[0]["error"] == "insufficient_scope"


def test_logged_tool_does_not_log_arguments(caplog):
    auth = FakeAuth(make_auth_info())

    @logged_tool("echo", auth_provider=auth)
    def echo(secret: str) -> str:
        return secret

    with caplog.at_level(logging.INFO, logger="nexova.mcp"):
        echo("super-secret-token")

    assert "super-secret-token" not in caplog.text
