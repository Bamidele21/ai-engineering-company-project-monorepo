"""OAuth resource-server behaviour: 401 auth, 403 authz, discovery."""

from __future__ import annotations

import pytest
from mcpauth.exceptions import (
    BearerAuthExceptionCode,
    MCPAuthBearerAuthException,
    MCPAuthTokenVerificationException,
    MCPAuthTokenVerificationExceptionCode,
)
from mcpauth.utils import create_resource_metadata_endpoint
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from nexova_mcp.auth import build_auth, require_scopes
from nexova_mcp.errors import ErrorCode, map_mcpauth_code
from tests.helpers import (
    ALL_SCOPES,
    ISSUER,
    RESOURCE,
    FakeAuth,
    make_auth_info,
    make_server_config,
)


def _protected_app(settings, verify, *, audience=RESOURCE, required_scopes=None):
    auth = build_auth(settings, server_config=make_server_config())
    middleware = Middleware(
        auth.bearer_auth_middleware(
            verify,
            resource=RESOURCE,
            audience=audience,
            required_scopes=required_scopes,
        )
    )

    async def endpoint(request):
        return JSONResponse({"ok": True})

    return Starlette(
        routes=[Route("/", endpoint)],
        middleware=[middleware],
    )


def test_missing_token_is_401(settings):
    app = _protected_app(settings, lambda token: make_auth_info())
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 401
    assert "WWW-Authenticate" in response.headers
    assert response.json()["error"]


def test_invalid_token_is_401(settings):
    def verify(token):
        raise MCPAuthTokenVerificationException(
            MCPAuthTokenVerificationExceptionCode.INVALID_TOKEN
        )

    app = _protected_app(settings, verify)
    with TestClient(app) as client:
        response = client.get(
            "/", headers={"Authorization": "Bearer not-a-real-token"}
        )
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_token"


def test_valid_token_reaches_endpoint(settings):
    app = _protected_app(settings, lambda token: make_auth_info())
    with TestClient(app) as client:
        response = client.get(
            "/", headers={"Authorization": "Bearer valid-token"}
        )
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_wrong_audience_is_401(settings):
    info = make_auth_info(audience="https://someone-else.test/api")
    app = _protected_app(settings, lambda token: info)
    with TestClient(app) as client:
        response = client.get(
            "/", headers={"Authorization": "Bearer valid-token"}
        )
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_audience"


def test_global_required_scope_is_403(settings):
    info = make_auth_info(scopes=("inventory:read",))
    app = _protected_app(
        settings,
        lambda token: info,
        required_scopes=["incidents:write"],
    )
    with TestClient(app) as client:
        response = client.get(
            "/", headers={"Authorization": "Bearer valid-token"}
        )
    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "missing_required_scopes"
    assert body["missing_scopes"] == ["incidents:write"]


def test_require_scopes_helper_accepts_and_rejects():
    ok_info = make_auth_info(scopes=ALL_SCOPES)
    assert require_scopes(FakeAuth(ok_info), ["inventory:read"]) is ok_info

    limited = FakeAuth(make_auth_info(scopes=("inventory:read",)))
    with pytest.raises(MCPAuthBearerAuthException) as exc:
        require_scopes(limited, ["incidents:write"])
    assert exc.value.code == BearerAuthExceptionCode.MISSING_REQUIRED_SCOPES


def test_discovery_metadata_is_served(settings):
    auth = build_auth(settings, server_config=make_server_config())
    app = Starlette(routes=[*auth.resource_metadata_router().routes])
    path = create_resource_metadata_endpoint(RESOURCE)

    with TestClient(app) as client:
        response = client.get(path)

    assert response.status_code == 200
    body = response.json()
    assert body["resource"] == RESOURCE
    assert set(body["scopes_supported"]) == set(ALL_SCOPES)
    assert body["authorization_servers"] == [ISSUER]


def test_build_auth_retries_oidc_discovery(monkeypatch, settings):
    from dataclasses import replace

    from nexova_mcp import auth as auth_module

    good = make_server_config()
    calls = {"count": 0}

    def fake_fetch(issuer, server_type):
        calls["count"] += 1
        if calls["count"] < 3:
            raise RuntimeError("Keycloak not ready")
        return good

    monkeypatch.setattr(auth_module, "fetch_server_config", fake_fetch)
    retry_settings = replace(
        settings, discovery_attempts=5, discovery_delay_seconds=0.0
    )

    built = auth_module.build_auth(retry_settings)

    assert calls["count"] == 3
    assert built.resource_metadata_router() is not None


def test_build_auth_fails_after_exhausting_retries(monkeypatch, settings):
    from dataclasses import replace

    from nexova_mcp import auth as auth_module

    calls = {"count": 0}

    def always_fail(issuer, server_type):
        calls["count"] += 1
        raise RuntimeError("provider down")

    monkeypatch.setattr(auth_module, "fetch_server_config", always_fail)
    retry_settings = replace(
        settings, discovery_attempts=3, discovery_delay_seconds=0.0
    )

    with pytest.raises(RuntimeError):
        auth_module.build_auth(retry_settings)
    assert calls["count"] == 3


def test_error_code_mapping_matches_documented_taxonomy():
    assert map_mcpauth_code("missing_auth_header") is ErrorCode.UNAUTHENTICATED
    assert map_mcpauth_code("invalid_token") is ErrorCode.INVALID_TOKEN
    assert (
        map_mcpauth_code("missing_required_scopes")
        is ErrorCode.INSUFFICIENT_SCOPE
    )
    assert map_mcpauth_code("something-unexpected") is ErrorCode.UNAUTHENTICATED
