"""Shared, network-free fixtures for the MCP server tests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mcpauth.config import (
    AuthServerConfig,
    AuthServerType,
    AuthorizationServerMetadata,
)
from mcpauth.types import AuthInfo

ISSUER = "https://issuer.test/realms/nexova"
RESOURCE = "http://localhost:8100/mcp"
ALL_SCOPES = ("incidents:read", "incidents:write", "inventory:read")


def make_server_config() -> AuthServerConfig:
    """A compliant OIDC metadata object that never touches the network."""

    metadata = AuthorizationServerMetadata(
        issuer=ISSUER,
        authorization_endpoint=f"{ISSUER}/protocol/openid-connect/auth",
        token_endpoint=f"{ISSUER}/protocol/openid-connect/token",
        jwks_uri=f"{ISSUER}/protocol/openid-connect/certs",
        response_types_supported=["code"],
        grant_types_supported=["authorization_code", "client_credentials"],
        code_challenge_methods_supported=["S256"],
    )
    return AuthServerConfig(metadata=metadata, type=AuthServerType.OIDC)


def make_auth_info(
    *,
    scopes: tuple[str, ...] | None = ALL_SCOPES,
    subject: str = "svc-agent",
    client_id: str = "nexova-agent",
    audience: str = RESOURCE,
    issuer: str = ISSUER,
    token: str = "valid-token",
) -> AuthInfo:
    return AuthInfo(
        token=token,
        issuer=issuer,
        client_id=client_id,
        scopes=list(ALL_SCOPES if scopes is None else scopes),
        subject=subject,
        audience=audience,
        claims={},
    )


@dataclass
class FakeAuth:
    """Minimal ``MCPAuth``-shaped object for unit-testing tools/logging."""

    info: Any | None

    @property
    def auth_info(self) -> Any | None:
        return self.info
