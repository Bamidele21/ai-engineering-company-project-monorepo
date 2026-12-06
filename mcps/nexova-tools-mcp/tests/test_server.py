"""ASGI wiring: health, discovery, auth gate, and per-tool scope gate."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from mcpauth.utils import create_resource_metadata_endpoint
from starlette.testclient import TestClient

from nexova_mcp.config import Settings
from nexova_mcp.errors import ErrorCode, ToolError
from nexova_mcp.server import _transport_security, create_server, make_whoami
from tests.helpers import ALL_SCOPES, RESOURCE, FakeAuth, make_auth_info

EXPECTED_TOOL_SCOPES = {
    "whoami": (),
    "create_incident": ("incidents:write",),
    "get_incident_status": ("incidents:read",),
    "update_incident_status": ("incidents:write",),
    "query_inventory": ("inventory:read",),
}

MCP_HEADERS = {
    "Authorization": "Bearer valid-token",
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def _tools_call(tool: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": {}},
    }


def test_health_is_unauthenticated(build_app):
    app = build_app()
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "nexova-tools-mcp"


def test_metadata_is_unauthenticated(build_app):
    app = build_app()
    path = create_resource_metadata_endpoint(RESOURCE)
    with TestClient(app) as client:
        response = client.get(path)
    assert response.status_code == 200
    body = response.json()
    assert body["resource"] == RESOURCE
    assert set(body["scopes_supported"]) == set(ALL_SCOPES)


def test_mcp_without_token_is_401(build_app):
    app = build_app()
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert response.status_code == 401
    assert "WWW-Authenticate" in response.headers


def test_mcp_with_invalid_token_is_401(build_app):
    app = build_app()
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": "Bearer wrong"},
            json=_tools_call("whoami"),
        )
    assert response.status_code == 401


def test_missing_tool_scope_is_403_before_tool_runs(build_app):
    app = build_app(
        scopes=("inventory:read",),
        tool_scopes={"whoami": ("incidents:write",)},
    )
    with TestClient(app) as client:
        response = client.post(
            "/mcp", headers=MCP_HEADERS, json=_tools_call("whoami")
        )
    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "insufficient_scope"
    assert body["missing_scopes"] == ["incidents:write"]
    assert body["tool"] == "whoami"


def test_tool_with_required_scope_is_not_blocked(build_app):
    app = build_app(
        scopes=ALL_SCOPES,
        tool_scopes={"whoami": ("inventory:read",)},
    )
    with TestClient(app) as client:
        response = client.post(
            "/mcp", headers=MCP_HEADERS, json=_tools_call("whoami")
        )
    # It reaches the MCP transport (which may ask for initialize/session),
    # but the authorization gate must not block it.
    assert response.status_code != 403


def _server():
    return create_server(
        FakeAuth(None),
        Settings(),
        incidents_client=MagicMock(),
        inventory_client=MagicMock(),
    )


def test_whoami_is_discoverable_with_schema():
    mcp, tool_scopes = _server()
    assert tool_scopes == EXPECTED_TOOL_SCOPES

    tool = mcp._tool_manager.get_tool("whoami")
    assert tool is not None
    assert tool.name == "whoami"
    assert tool.description
    assert tool.parameters["type"] == "object"


def test_all_tools_are_discoverable_with_scopes():
    mcp, _ = _server()
    for name in EXPECTED_TOOL_SCOPES:
        tool = mcp._tool_manager.get_tool(name)
        assert tool is not None, f"{name} is not registered"
        assert tool.name == name
        assert tool.description
        assert tool.parameters["type"] == "object"


def test_scope_gate_blocks_create_incident_without_write_scope(build_app):
    app = build_app(scopes=("incidents:read",))
    with TestClient(app) as client:
        response = client.post(
            "/mcp", headers=MCP_HEADERS, json=_tools_call("create_incident")
        )
    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "insufficient_scope"
    assert body["missing_scopes"] == ["incidents:write"]


def test_transport_security_includes_resource_and_container_hosts():
    settings = Settings(resource_url="https://abc-8100.app.github.dev/mcp")
    security = _transport_security(settings)

    assert security.enable_dns_rebinding_protection is True
    assert "mcp-server:*" in security.allowed_hosts
    assert "abc-8100.app.github.dev" in security.allowed_hosts
    assert "https://www.mcpplayground.tech" in security.allowed_origins


def test_transport_security_respects_overrides_and_disable():
    settings = Settings(
        resource_url="https://public.test/mcp",
        allowed_hosts=("custom.test",),
        allowed_origins=("https://custom-origin.test",),
        enable_dns_rebinding_protection=False,
    )
    security = _transport_security(settings)

    assert security.enable_dns_rebinding_protection is False
    assert "custom.test" in security.allowed_hosts
    assert "public.test" in security.allowed_hosts
    assert "mcp-server:*" not in security.allowed_hosts
    assert security.allowed_origins == ["https://custom-origin.test"]


def test_scope_gate_blocks_inventory_without_scope(build_app):
    app = build_app(scopes=("incidents:read", "incidents:write"))
    with TestClient(app) as client:
        response = client.post(
            "/mcp", headers=MCP_HEADERS, json=_tools_call("query_inventory")
        )
    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "insufficient_scope"
    assert body["missing_scopes"] == ["inventory:read"]


def test_whoami_returns_verified_identity():
    info = make_auth_info(
        scopes=("inventory:read",), subject="svc", client_id="client"
    )
    result = make_whoami(FakeAuth(info))()
    assert result["ok"] is True
    assert result["data"] == {
        "subject": "svc",
        "client_id": "client",
        "issuer": info.issuer,
        "audience": info.audience,
        "scopes": ["inventory:read"],
    }


def test_whoami_without_auth_info_fails_closed():
    with pytest.raises(ToolError) as exc:
        make_whoami(FakeAuth(None))()
    assert exc.value.code is ErrorCode.UNAUTHENTICATED
