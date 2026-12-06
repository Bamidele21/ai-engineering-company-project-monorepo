"""Hermetic pytest bootstrap for the Nexova MCP server."""

from __future__ import annotations

from typing import Callable

import pytest
from mcpauth.exceptions import (
    MCPAuthTokenVerificationException,
    MCPAuthTokenVerificationExceptionCode,
)

from tests.helpers import (
    ALL_SCOPES,
    ISSUER,
    RESOURCE,
    make_auth_info,
    make_server_config,
)


@pytest.fixture
def settings():
    from nexova_mcp.config import Settings

    return Settings(
        resource_url=RESOURCE,
        issuer=ISSUER,
        audience=RESOURCE,
        scopes_supported=ALL_SCOPES,
        inventory_api_url="http://inventory.test",
        incidents_api_url="http://incidents.test",
        service_email="svc@test.local",
        service_password="pw",
    )


@pytest.fixture
def build_app(settings) -> Callable[..., object]:
    """Build the real ASGI app with an injected verifier (no Keycloak/network)."""

    from nexova_mcp.auth import build_auth
    from nexova_mcp.server import create_app

    def _build(
        *,
        scopes=ALL_SCOPES,
        subject: str = "svc-agent",
        client_id: str = "nexova-agent",
        audience: str = RESOURCE,
        tool_scopes: dict[str, tuple[str, ...]] | None = None,
        token: str = "valid-token",
    ):
        info = make_auth_info(
            scopes=scopes,
            subject=subject,
            client_id=client_id,
            audience=audience,
            token=token,
        )

        def verify(candidate: str):
            if candidate != token:
                raise MCPAuthTokenVerificationException(
                    MCPAuthTokenVerificationExceptionCode.INVALID_TOKEN
                )
            return info

        auth = build_auth(settings, server_config=make_server_config())
        return create_app(
            settings,
            auth=auth,
            verify=verify,
            tool_scopes=tool_scopes or {},
        )

    return _build
