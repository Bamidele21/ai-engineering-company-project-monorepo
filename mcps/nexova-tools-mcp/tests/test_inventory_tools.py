"""Inventory tool: read-only queries and explicit write rejection."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx

from nexova_mcp.clients.auth import ServiceTokenProvider
from nexova_mcp.clients.inventory import InventoryClient
from nexova_mcp.config import Settings
from nexova_mcp.errors import ErrorCode, ToolError
from nexova_mcp.server import create_server
from nexova_mcp.tools.inventory import make_query_inventory

BASE = "http://inventory.test"
PRODUCTS = [
    {
        "id": 1,
        "name": "Ergonomic mouse",
        "sku": "MOU-001",
        "category": "onboarding_equipment",
        "office": "Valencia",
        "programme_id": 3,
        "min_stock": 10,
        "current_stock": 30,
    },
    {
        "id": 2,
        "name": "A4 paper ream",
        "sku": "PAP-002",
        "category": "training_kit",
        "office": "Miami",
        "programme_id": 2,
        "min_stock": 10,
        "current_stock": 9,
    },
]


@pytest.fixture
def client():
    instance = InventoryClient(base_url=BASE, timeout=5.0)
    yield instance
    instance.close()


@respx.mock
def test_query_inventory_lists_all(respx_mock, client):
    route = respx_mock.get(f"{BASE}/inventory/products").mock(
        return_value=httpx.Response(200, json=PRODUCTS)
    )

    result = make_query_inventory(client)()

    assert result["ok"] is True
    assert result["data"]["count"] == 2
    assert route.called


@respx.mock
def test_query_inventory_filters_by_name_and_office(respx_mock, client):
    respx_mock.get(f"{BASE}/inventory/products").mock(
        return_value=httpx.Response(200, json=PRODUCTS)
    )

    result = make_query_inventory(client)(name="mouse", office="valencia")

    assert result["data"]["count"] == 1
    assert result["data"]["products"][0]["sku"] == "MOU-001"


@respx.mock
def test_query_inventory_filters_by_sku_and_category(respx_mock, client):
    respx_mock.get(f"{BASE}/inventory/products").mock(
        return_value=httpx.Response(200, json=PRODUCTS)
    )

    result = make_query_inventory(client)(sku="pap-002", category="training_kit")

    assert result["data"]["count"] == 1
    assert result["data"]["products"][0]["office"] == "Miami"


@respx.mock
def test_query_inventory_by_product_id(respx_mock, client):
    route = respx_mock.get(f"{BASE}/inventory/products/1").mock(
        return_value=httpx.Response(200, json=PRODUCTS[0])
    )

    result = make_query_inventory(client)(product_id=1)

    assert result["data"]["count"] == 1
    assert result["data"]["products"][0]["id"] == 1
    assert route.called


@respx.mock
def test_query_inventory_product_not_found(respx_mock, client):
    respx_mock.get(f"{BASE}/inventory/products/99").mock(
        return_value=httpx.Response(404, json={"detail": "Asset not found"})
    )

    with pytest.raises(ToolError) as exc:
        make_query_inventory(client)(product_id=99)

    assert exc.value.code is ErrorCode.PRODUCT_NOT_FOUND


@respx.mock
def test_write_operation_is_explicitly_rejected(respx_mock, client):
    with pytest.raises(ToolError) as exc:
        make_query_inventory(client)(sku="MOU-001", operation="update")

    assert exc.value.code is ErrorCode.NON_READ_OPERATION_REJECTED
    assert exc.value.details["allowed_operations"] == ["read"]
    assert str(exc.value).startswith("non_read_operation_rejected:")
    assert not respx_mock.calls


def test_invalid_category_is_rejected_without_http(client):
    with pytest.raises(ToolError) as exc:
        make_query_inventory(client)(category="hardware")
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


def test_invalid_office_is_rejected_without_http(client):
    with pytest.raises(ToolError) as exc:
        make_query_inventory(client)(office="Madrid")
    assert exc.value.code is ErrorCode.VALIDATION_ERROR


@respx.mock
def test_inventory_5xx_is_unavailable(respx_mock, client):
    respx_mock.get(f"{BASE}/inventory/products").mock(
        return_value=httpx.Response(503)
    )

    with pytest.raises(ToolError) as exc:
        make_query_inventory(client)()

    assert exc.value.code is ErrorCode.UPSTREAM_UNAVAILABLE


@respx.mock
def test_inventory_timeout_is_unavailable(respx_mock, client):
    respx_mock.get(f"{BASE}/inventory/products").mock(
        side_effect=httpx.ConnectTimeout("timed out")
    )

    with pytest.raises(ToolError) as exc:
        make_query_inventory(client)()

    assert exc.value.code is ErrorCode.UPSTREAM_UNAVAILABLE


# --- service authentication (inventory GETs require a logged-in user) ------


LOGIN_URL = "http://auth.test/auth/login"


def _service_auth() -> ServiceTokenProvider:
    return ServiceTokenProvider(
        LOGIN_URL,
        service_email="svc@nexova.test",
        service_password="pw",
    )


@respx.mock
def test_inventory_requests_send_service_token(respx_mock):
    login = respx_mock.post(LOGIN_URL).mock(
        return_value=httpx.Response(
            200, json={"access_token": "inventory-token", "expires_in": 3600}
        )
    )
    route = respx_mock.get(f"{BASE}/inventory/products").mock(
        return_value=httpx.Response(200, json=PRODUCTS)
    )

    auth = _service_auth()
    instance = InventoryClient(base_url=BASE, timeout=5.0, auth=auth)
    try:
        result = make_query_inventory(instance)()
    finally:
        instance.close()
        auth.close()

    assert result["ok"] is True
    assert login.called
    assert route.calls.last.request.headers["authorization"] == "Bearer inventory-token"


@respx.mock
def test_inventory_refreshes_expired_token_once(respx_mock):
    login = respx_mock.post(LOGIN_URL).mock(
        side_effect=[
            httpx.Response(
                200, json={"access_token": "first", "expires_in": 3600}
            ),
            httpx.Response(
                200, json={"access_token": "second", "expires_in": 3600}
            ),
        ]
    )
    route = respx_mock.get(f"{BASE}/inventory/products").mock(
        side_effect=[
            httpx.Response(
                401, json={"detail": "Invalid authentication credentials"}
            ),
            httpx.Response(200, json=PRODUCTS),
        ]
    )

    auth = _service_auth()
    instance = InventoryClient(base_url=BASE, timeout=5.0, auth=auth)
    try:
        result = make_query_inventory(instance)()
    finally:
        instance.close()
        auth.close()

    assert result["ok"] is True
    assert login.call_count == 2
    assert route.calls.last.request.headers["authorization"] == "Bearer second"


@respx.mock
def test_from_settings_logs_in_with_service_account(respx_mock):
    login = respx_mock.post(LOGIN_URL).mock(
        return_value=httpx.Response(
            200, json={"access_token": "settings-token", "expires_in": 3600}
        )
    )
    route = respx_mock.get(f"{BASE}/inventory/products").mock(
        return_value=httpx.Response(200, json=PRODUCTS)
    )
    settings = Settings(
        inventory_api_url=BASE,
        service_login_url=LOGIN_URL,
        service_email="svc@nexova.test",
        service_password="pw",
    )

    instance = InventoryClient.from_settings(settings)
    try:
        result = make_query_inventory(instance)()
    finally:
        instance.close()

    assert result["ok"] is True
    assert login.called
    assert route.calls.last.request.headers["authorization"] == "Bearer settings-token"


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


class _FakeInventory:
    def list_products(self):
        return PRODUCTS

    def get_product(self, product_id):
        return None


class _FakeIncidents:
    def list(self, **filters):
        return []

    def get(self, incident_id):
        return None


def _inventory_tool():
    mcp, _ = create_server(
        _Auth(),
        Settings(),
        incidents_client=_FakeIncidents(),
        inventory_client=_FakeInventory(),
    )
    return mcp._tool_manager.get_tool("query_inventory")


def test_blank_optional_fields_are_coerced_by_schema():
    tool = _inventory_tool()

    result = asyncio.run(
        tool.run(
            {
                "product_id": "",
                "name": "",
                "sku": "MOU-001",
                "category": "",
                "office": "",
                "operation": "",
            }
        )
    )

    assert result["ok"] is True
    assert result["data"]["count"] == 1


def test_blank_operation_defaults_to_read():
    tool = _inventory_tool()

    result = asyncio.run(tool.run({"operation": ""}))

    assert result["ok"] is True
    assert result["data"]["count"] == len(PRODUCTS)


def test_negative_product_id_is_rejected_by_schema():
    tool = _inventory_tool()

    with pytest.raises(Exception) as exc:
        asyncio.run(tool.run({"product_id": -1}))

    assert "validation_error" in str(exc.value)
