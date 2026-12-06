"""Incidents tools: happy, edge, failure, and lifecycle mapping."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import respx

from nexova_mcp.clients.incidents import IncidentsClient
from nexova_mcp.config import Settings
from nexova_mcp.errors import ErrorCode, ToolError
from nexova_mcp.server import create_server
from nexova_mcp.tools.incidents import (
    make_create_incident,
    make_get_incident_status,
    make_update_incident_status,
)

BASE = "http://incidents.test"
INCIDENT_ID = "11111111-1111-1111-1111-111111111111"
INCIDENT = {
    "id": INCIDENT_ID,
    "title": "Office printer offline",
    "description": "The third-floor printer is not responding.",
    "category": "technical_failure",
    "status": "open",
    "origin": "branch",
    "branch": "central",
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-01T00:00:00Z",
}


@pytest.fixture
def client():
    instance = IncidentsClient(
        base_url=BASE,
        service_email="svc@nexova.test",
        service_password="pw",
        timeout=5.0,
    )
    yield instance
    instance.close()


def _login(respx_mock, token: str = "app-token") -> None:
    respx_mock.post(f"{BASE}/auth/login").mock(
        return_value=httpx.Response(
            200, json={"access_token": token, "expires_in": 3600}
        )
    )


def _create_payload(**overrides):
    payload = {
        "title": "Office printer offline",
        "description": "The third-floor printer is not responding.",
        "category": "technical_failure",
        "origin": "branch",
        "branch": "central",
    }
    payload.update(overrides)
    return payload


@respx.mock
def test_create_incident_happy_path(respx_mock, client):
    _login(respx_mock)
    route = respx_mock.post(f"{BASE}/api/incidents").mock(
        return_value=httpx.Response(201, json=INCIDENT)
    )

    result = make_create_incident(client)(**_create_payload())

    assert result["ok"] is True
    assert result["data"]["id"] == INCIDENT_ID
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer app-token"
    body = json.loads(request.content)
    assert body["category"] == "technical_failure"
    assert "status" not in body


@respx.mock
def test_create_incident_sends_optional_status(respx_mock, client):
    _login(respx_mock)
    route = respx_mock.post(f"{BASE}/api/incidents").mock(
        return_value=httpx.Response(
            201, json={**INCIDENT, "status": "in_progress"}
        )
    )

    result = make_create_incident(client)(
        **_create_payload(status="in_progress")
    )

    assert result["data"]["status"] == "in_progress"
    assert json.loads(route.calls.last.request.content)["status"] == "in_progress"


@respx.mock
def test_create_incident_rejects_invalid_category_without_http(respx_mock, client):
    with pytest.raises(ToolError) as exc:
        make_create_incident(client)(
            **_create_payload(category="not_a_category")
        )

    assert exc.value.code is ErrorCode.VALIDATION_ERROR
    assert not respx_mock.calls


@respx.mock
def test_create_incident_maps_field_errors(respx_mock, client):
    _login(respx_mock)
    respx_mock.post(f"{BASE}/api/incidents").mock(
        return_value=httpx.Response(
            400,
            json={
                "detail": {
                    "errors": [
                        {"field": "title", "message": "Title is required."}
                    ]
                }
            },
        )
    )

    with pytest.raises(ToolError) as exc:
        make_create_incident(client)(**_create_payload())

    assert exc.value.code is ErrorCode.VALIDATION_ERROR
    assert exc.value.details["field_errors"][0]["field"] == "title"


@respx.mock
def test_get_incident_by_uuid(respx_mock, client):
    _login(respx_mock)
    route = respx_mock.get(f"{BASE}/api/incidents/{INCIDENT_ID}").mock(
        return_value=httpx.Response(200, json=INCIDENT)
    )

    result = make_get_incident_status(client)(incident_id=INCIDENT_ID)

    assert result["data"]["count"] == 1
    assert result["data"]["incidents"][0]["id"] == INCIDENT_ID
    assert route.called


@respx.mock
def test_get_incident_list_with_filters(respx_mock, client):
    _login(respx_mock)
    route = respx_mock.get(f"{BASE}/api/incidents").mock(
        return_value=httpx.Response(200, json=[INCIDENT])
    )

    result = make_get_incident_status(client)(status="open", branch="central")

    assert result["data"]["count"] == 1
    request = route.calls.last.request
    assert request.url.params["status"] == "open"
    assert request.url.params["branch"] == "central"


def test_get_incident_requires_identifier_or_filter(client):
    with pytest.raises(ToolError) as exc:
        make_get_incident_status(client)()
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


def test_get_incident_rejects_non_uuid(client):
    with pytest.raises(ToolError) as exc:
        make_get_incident_status(client)(incident_id="482")
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


@respx.mock
def test_get_incident_not_found(respx_mock, client):
    _login(respx_mock)
    respx_mock.get(f"{BASE}/api/incidents/{INCIDENT_ID}").mock(
        return_value=httpx.Response(404, json={"detail": "Incident not found"})
    )

    with pytest.raises(ToolError) as exc:
        make_get_incident_status(client)(incident_id=INCIDENT_ID)

    assert exc.value.code is ErrorCode.INCIDENT_NOT_FOUND


@respx.mock
def test_update_status_uses_lifecycle_endpoint(respx_mock, client):
    _login(respx_mock)
    route = respx_mock.patch(
        f"{BASE}/api/incidents/{INCIDENT_ID}/status"
    ).mock(
        return_value=httpx.Response(
            200, json={**INCIDENT, "status": "in_progress"}
        )
    )

    result = make_update_incident_status(client)(
        incident_id=INCIDENT_ID, status="in_progress"
    )

    assert result["data"]["status"] == "in_progress"
    assert route.called
    assert json.loads(route.calls.last.request.content) == {
        "status": "in_progress"
    }


@respx.mock
def test_update_status_maps_invalid_transition(respx_mock, client):
    _login(respx_mock)
    respx_mock.patch(f"{BASE}/api/incidents/{INCIDENT_ID}/status").mock(
        return_value=httpx.Response(
            400,
            json={
                "detail": {
                    "errors": [
                        {
                            "field": "status",
                            "message": (
                                "An incident cannot move from 'resolved' "
                                "to 'open'."
                            ),
                        }
                    ]
                }
            },
        )
    )

    with pytest.raises(ToolError) as exc:
        make_update_incident_status(client)(
            incident_id=INCIDENT_ID, status="open"
        )

    assert exc.value.code is ErrorCode.INVALID_TRANSITION


def test_update_status_rejects_unknown_status(client):
    with pytest.raises(ToolError) as exc:
        make_update_incident_status(client)(
            incident_id=INCIDENT_ID, status="archived"
        )
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


@respx.mock
def test_upstream_5xx_is_unavailable(respx_mock, client):
    _login(respx_mock)
    respx_mock.get(f"{BASE}/api/incidents").mock(
        return_value=httpx.Response(503)
    )

    with pytest.raises(ToolError) as exc:
        make_get_incident_status(client)(status="open")

    assert exc.value.code is ErrorCode.UPSTREAM_UNAVAILABLE


@respx.mock
def test_login_failure_is_unavailable(respx_mock, client):
    respx_mock.post(f"{BASE}/auth/login").mock(
        return_value=httpx.Response(401)
    )

    with pytest.raises(ToolError) as exc:
        make_get_incident_status(client)(status="open")

    assert exc.value.code is ErrorCode.UPSTREAM_UNAVAILABLE


@respx.mock
def test_missing_service_credentials_is_unavailable(respx_mock):
    unconfigured = IncidentsClient(base_url=BASE)
    try:
        with pytest.raises(ToolError) as exc:
            make_get_incident_status(unconfigured)(status="open")
    finally:
        unconfigured.close()

    assert exc.value.code is ErrorCode.UPSTREAM_UNAVAILABLE
    assert not respx_mock.calls


@respx.mock
def test_login_uses_configured_login_url(respx_mock):
    login = respx_mock.post("http://auth.test/auth/login").mock(
        return_value=httpx.Response(
            200, json={"access_token": "svc-token", "expires_in": 3600}
        )
    )
    respx_mock.get(f"{BASE}/api/incidents").mock(
        return_value=httpx.Response(200, json=[INCIDENT])
    )

    separate_login = IncidentsClient(
        base_url=BASE,
        service_email="svc@nexova.test",
        service_password="pw",
        login_url="http://auth.test/auth/login",
    )
    try:
        result = make_get_incident_status(separate_login)(status="open")
    finally:
        separate_login.close()

    assert result["data"]["count"] == 1
    assert login.called


@respx.mock
def test_expired_token_is_refreshed_once(respx_mock, client):
    login = respx_mock.post(f"{BASE}/auth/login").mock(
        side_effect=[
            httpx.Response(
                200, json={"access_token": "first", "expires_in": 3600}
            ),
            httpx.Response(
                200, json={"access_token": "second", "expires_in": 3600}
            ),
        ]
    )
    route = respx_mock.get(f"{BASE}/api/incidents").mock(
        side_effect=[
            httpx.Response(
                401, json={"detail": "Invalid authentication credentials"}
            ),
            httpx.Response(200, json=[INCIDENT]),
        ]
    )

    result = make_get_incident_status(client)(status="open")

    assert result["data"]["count"] == 1
    assert login.call_count == 2
    assert route.calls.last.request.headers["authorization"] == "Bearer second"


# --- MCP schema-level coercion (what Playground sends) --------------------


class _Info:
    subject = "svc"
    client_id = "client"
    issuer = "issuer"
    audience = "nexova-mcp"
    scopes = ["incidents:read", "incidents:write", "inventory:read"]
    token = "token"
    claims: dict = {}


class _Auth:
    auth_info = _Info()


class _FakeIncidents:
    def __init__(self):
        self.calls: list[dict] = []

    def list(self, **filters):
        self.calls.append(filters)
        return []

    def get(self, incident_id):
        return None


class _FakeInventory:
    def list_products(self):
        return []

    def get_product(self, product_id):
        return None


def _incident_tool(name: str):
    fake = _FakeIncidents()
    mcp, _ = create_server(
        _Auth(),
        Settings(),
        incidents_client=fake,
        inventory_client=_FakeInventory(),
    )
    return mcp._tool_manager.get_tool(name), fake


def test_blank_optional_incident_filters_are_coerced():
    tool, fake = _incident_tool("get_incident_status")

    result = asyncio.run(
        tool.run(
            {
                "incident_id": "",
                "status": "",
                "origin": "",
                "branch": "central",
                "category": "",
            }
        )
    )

    assert result["ok"] is True
    assert result["data"]["count"] == 0
    assert fake.calls[-1] == {
        "status": None,
        "origin": None,
        "branch": "central",
        "category": None,
    }


def test_all_blank_incident_filters_is_a_validation_error():
    tool, _ = _incident_tool("get_incident_status")

    with pytest.raises(Exception) as exc:
        asyncio.run(
            tool.run(
                {
                    "incident_id": "",
                    "status": "",
                    "origin": "",
                    "branch": "",
                    "category": "",
                }
            )
        )

    assert "validation_error" in str(exc.value)
