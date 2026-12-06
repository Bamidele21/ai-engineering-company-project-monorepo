"""Tests for the MCP-backed agent tools (langchain-mcp-adapters client)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from langchain_core.tools import ToolException

from services.support_agent.tools import mcp_tools
from services.support_agent.tools.contracts import (
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_INVALID_RESPONSE,
    TOOL_NOT_FOUND,
    TOOL_TIMEOUT,
    TOOL_UNAUTHORIZED,
    TOOL_UNAVAILABLE,
    IncidentQuery,
    InventoryQuery,
)
from services.support_agent.tools.mcp_tools import (
    McpAgentConfig,
    McpTokenProvider,
    McpToolError,
    MCPToolCaller,
    lookup_incident,
    lookup_inventory,
)

INCIDENT_ID = "3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b"
INCIDENT = {
    "id": INCIDENT_ID,
    "title": "customer text",
    "description": "should never reach the trace",
    "status": "open",
    "category": "technical_failure",
    "origin": "customer",
    "branch": "central",
    "created_at": "2026-12-01T08:00:00+00:00",
    "updated_at": "2026-12-01T09:00:00+00:00",
}
PRODUCT = {
    "id": 3,
    "name": "Ergonomic mouse",
    "sku": "NXV-PER-001",
    "category": "onboarding_equipment",
    "office": "Valencia",
    "programme_id": 3,
    "min_stock": 10,
    "current_stock": 30,
}


class _FakeCaller:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    def call_tool(self, name, arguments, *, timeout=None):
        self.calls.append((name, arguments))
        if self.error is not None:
            raise self.error
        return self.payload


def _envelope(data):
    return {"ok": True, "data": data}


# --- lookup mapping -------------------------------------------------------


def test_lookup_incident_found_projects_safe_fields_only():
    caller = _FakeCaller(_envelope({"count": 1, "incidents": [INCIDENT]}))

    result = lookup_incident(IncidentQuery(incident_id=INCIDENT_ID), caller=caller)

    assert result.outcome == TOOL_FOUND
    assert caller.calls == [("get_incident_status", {"incident_id": INCIDENT_ID})]
    assert result.records[0]["id"] == INCIDENT_ID
    assert result.records[0]["status"] == "open"
    assert "title" not in result.records[0]
    assert "description" not in result.records[0]


def test_lookup_incident_filters_are_forwarded():
    caller = _FakeCaller(_envelope({"count": 0, "incidents": []}))

    result = lookup_incident(
        IncidentQuery.from_mapping({"status": "open", "branch": "central"}),
        caller=caller,
    )

    assert result.outcome == TOOL_EMPTY
    assert caller.calls == [
        ("get_incident_status", {"status": "open", "branch": "central"})
    ]


def test_lookup_incident_not_found_and_unavailable():
    not_found = _FakeCaller(error=McpToolError(TOOL_NOT_FOUND, "missing"))
    unavailable = _FakeCaller(error=McpToolError(TOOL_TIMEOUT, "slow"))

    assert (
        lookup_incident(IncidentQuery(incident_id=INCIDENT_ID), caller=not_found).outcome
        == TOOL_NOT_FOUND
    )
    assert (
        lookup_incident(
            IncidentQuery(incident_id=INCIDENT_ID), caller=unavailable
        ).outcome
        == TOOL_TIMEOUT
    )


def test_lookup_incident_rejects_missing_lookup_without_calling():
    caller = _FakeCaller(_envelope({}))

    result = lookup_incident(IncidentQuery(), caller=caller)

    assert result.outcome == TOOL_INVALID_RESPONSE
    assert caller.calls == []


def test_lookup_incident_unexpected_payload_is_invalid():
    caller = _FakeCaller({"ok": True, "data": {"nope": []}})

    result = lookup_incident(IncidentQuery(incident_id=INCIDENT_ID), caller=caller)

    assert result.outcome == TOOL_INVALID_RESPONSE


def test_lookup_inventory_found_and_filters():
    caller = _FakeCaller(_envelope({"count": 1, "products": [PRODUCT]}))

    result = lookup_inventory(InventoryQuery(sku="NXV-PER-001"), caller=caller)

    assert result.outcome == TOOL_FOUND
    assert caller.calls == [("query_inventory", {"sku": "NXV-PER-001"})]
    assert result.records[0]["sku"] == "NXV-PER-001"
    assert "title" not in result.records[0]


def test_lookup_inventory_empty_and_not_found():
    empty = _FakeCaller(_envelope({"count": 0, "products": []}))
    missing = _FakeCaller(error=McpToolError(TOOL_NOT_FOUND, "missing"))

    assert (
        lookup_inventory(InventoryQuery(name="unicorn"), caller=empty).outcome
        == TOOL_EMPTY
    )
    assert (
        lookup_inventory(InventoryQuery(product_id=99), caller=missing).outcome
        == TOOL_NOT_FOUND
    )


def test_lookup_inventory_rejects_missing_lookup_without_calling():
    caller = _FakeCaller(_envelope({}))

    result = lookup_inventory(InventoryQuery(), caller=caller)

    assert result.outcome == TOOL_INVALID_RESPONSE
    assert caller.calls == []


# --- adapter invocation / payload extraction -----------------------------


class _Artifact:
    def __init__(self, structured):
        self.structured_content = structured


class _FakeTool:
    def __init__(self, name, *, result=None, side_effect=None):
        self.name = name
        self._result = result
        self._side_effect = list(side_effect or [])
        self.arguments = None

    async def ainvoke(self, arguments):
        self.arguments = arguments
        if self._side_effect:
            outcome = self._side_effect.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        return self._result


class _FakeAgentClient:
    instances: list["_FakeAgentClient"] = []
    tools: list[_FakeTool] = []

    def __init__(self, connections, *, handle_tool_errors=True):
        self.connections = connections
        self.handle_tool_errors = handle_tool_errors
        _FakeAgentClient.instances.append(self)

    async def get_tools(self):
        return list(_FakeAgentClient.tools)


class _TokenProvider:
    def __init__(self, token="token-1"):
        self.token_value = token
        self.invalidated = 0
        self.calls = 0

    def token(self):
        self.calls += 1
        return self.token_value

    def invalidate(self):
        self.invalidated += 1
        self.token_value = f"{self.token_value}-refreshed"


def _caller_with_tools(monkeypatch, tools, *, timeout=10.0):
    _FakeAgentClient.instances = []
    _FakeAgentClient.tools = tools
    monkeypatch.setattr(mcp_tools, "MultiServerMCPClient", _FakeAgentClient)
    tokens = _TokenProvider()
    caller = MCPToolCaller(
        McpAgentConfig(
            server_url="http://mcp.test/mcp", timeout_seconds=timeout
        ),
        token_provider=tokens,
    )
    return caller, tokens


def test_caller_injects_bearer_header_and_parses_text(monkeypatch):
    tool = _FakeTool(
        "get_incident_status",
        result=json.dumps(_envelope({"count": 1, "incidents": [INCIDENT]})),
    )
    caller, _ = _caller_with_tools(monkeypatch, [tool])

    payload = caller.call_tool("get_incident_status", {"incident_id": INCIDENT_ID})

    assert payload["ok"] is True
    connection = _FakeAgentClient.instances[-1].connections["nexova"]
    assert connection["url"] == "http://mcp.test/mcp"
    assert connection["headers"]["Authorization"] == "Bearer token-1"
    assert tool.arguments == {"incident_id": INCIDENT_ID}


def test_caller_prefers_structured_artifact(monkeypatch):
    tool = _FakeTool(
        "query_inventory",
        result=("ignored text", _Artifact(_envelope({"count": 1, "products": [PRODUCT]}))),
    )
    caller, _ = _caller_with_tools(monkeypatch, [tool])

    payload = caller.call_tool("query_inventory", {"sku": "NXV-PER-001"})

    assert payload["data"]["products"][0]["sku"] == "NXV-PER-001"


def test_caller_maps_tool_exception_code(monkeypatch):
    tool = _FakeTool(
        "get_incident_status",
        side_effect=[
            ToolException(
                "Error executing tool get_incident_status: "
                "incident_not_found: No incident was found."
            )
        ],
    )
    caller, _ = _caller_with_tools(monkeypatch, [tool])

    with pytest.raises(McpToolError) as exc:
        caller.call_tool("get_incident_status", {"incident_id": INCIDENT_ID})

    assert exc.value.outcome == TOOL_NOT_FOUND


def test_caller_refreshes_token_once_on_unauthorized(monkeypatch):
    tool = _FakeTool(
        "get_incident_status",
        side_effect=[
            ToolException(
                "Error executing tool get_incident_status: "
                "insufficient_scope: missing scope."
            ),
            _envelope({"count": 1, "incidents": [INCIDENT]}),
        ],
    )
    caller, tokens = _caller_with_tools(monkeypatch, [tool])

    payload = caller.call_tool("get_incident_status", {"incident_id": INCIDENT_ID})

    assert payload["ok"] is True
    assert tokens.invalidated == 1
    assert tokens.calls == 2
    assert (
        _FakeAgentClient.instances[-1].connections["nexova"]["headers"][
            "Authorization"
        ]
        == "Bearer token-1-refreshed"
    )


class _SlowTool:
    name = "get_incident_status"

    async def ainvoke(self, arguments):
        import asyncio

        await asyncio.sleep(0.5)
        return _envelope({"count": 0, "incidents": []})


def test_caller_times_out(monkeypatch):
    caller, _ = _caller_with_tools(monkeypatch, [_SlowTool()], timeout=0.05)

    with pytest.raises(McpToolError) as exc:
        caller.call_tool("get_incident_status", {"incident_id": INCIDENT_ID})

    assert exc.value.outcome == TOOL_TIMEOUT


def test_lookup_incident_generic_exception_is_unavailable():
    class _BoomCaller:
        def call_tool(self, name, arguments, *, timeout=None):
            raise RuntimeError("boom")

    result = lookup_incident(
        IncidentQuery(incident_id=INCIDENT_ID), caller=_BoomCaller()
    )

    assert result.outcome == TOOL_UNAVAILABLE


def test_caller_unknown_tool_is_invalid(monkeypatch):
    caller, _ = _caller_with_tools(monkeypatch, [])

    with pytest.raises(McpToolError) as exc:
        caller.call_tool("create_incident", {})

    assert exc.value.outcome == TOOL_INVALID_RESPONSE


# --- token provider -------------------------------------------------------


@respx.mock
def test_token_provider_caches_and_refreshes():
    route = respx.post("http://auth.test/token").mock(
        side_effect=[
            httpx.Response(200, json={"access_token": "one", "expires_in": 3600}),
            httpx.Response(200, json={"access_token": "two", "expires_in": 3600}),
        ]
    )
    provider = McpTokenProvider(
        McpAgentConfig(token_url="http://auth.test/token")
    )
    try:
        assert provider.token() == "one"
        assert provider.token() == "one"
        assert route.call_count == 1

        provider.invalidate()
        assert provider.token() == "two"
        assert route.call_count == 2
    finally:
        provider.close()


@respx.mock
def test_token_provider_failure_is_unavailable():
    respx.post("http://auth.test/token").mock(
        return_value=httpx.Response(401, json={"error": "invalid_client"})
    )
    provider = McpTokenProvider(
        McpAgentConfig(token_url="http://auth.test/token")
    )
    try:
        with pytest.raises(McpToolError) as exc:
            provider.token()
    finally:
        provider.close()

    assert exc.value.outcome == TOOL_UNAVAILABLE


def test_mcp_config_reads_env(monkeypatch):
    monkeypatch.setattr(mcp_tools, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("MCP_SERVER_URL", "http://mcp.example/mcp")
    monkeypatch.setenv("MCP_AGENT_TOKEN_URL", "http://auth.example/token")
    monkeypatch.setenv("MCP_AGENT_CLIENT_ID", "agent")
    monkeypatch.setenv("MCP_AGENT_CLIENT_SECRET", "secret")
    monkeypatch.setenv("MCP_AGENT_SCOPES", "incidents:read")
    monkeypatch.setenv("MCP_AGENT_TIMEOUT_SECONDS", "12")

    config = McpAgentConfig.from_env()

    assert config.server_url == "http://mcp.example/mcp"
    assert config.token_url == "http://auth.example/token"
    assert config.client_id == "agent"
    assert config.client_secret == "secret"
    assert config.scopes == "incidents:read"
    assert config.timeout_seconds == 12.0
