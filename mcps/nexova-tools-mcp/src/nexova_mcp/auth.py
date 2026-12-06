"""OAuth 2.1 resource-server wiring through ``mcpauth``.

The server never implements its own OAuth flow: ``mcpauth`` publishes the
Protected Resource Metadata (RFC 9728), validates bearer JWTs against the
configured OIDC provider's JWKS, and enforces issuer/audience/scopes. This
module only configures it and adds a pre-dispatch scope check so a missing
scope yields a real HTTP 403 (distinct from the 401 authentication failure).

FastMCP's built-in auth is deliberately not used.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable, Iterable, Mapping, Sequence

from mcpauth import MCPAuth
from mcpauth.config import AuthServerConfig, AuthServerType
from mcpauth.exceptions import (
    BearerAuthExceptionCode,
    MCPAuthBearerAuthException,
    MCPAuthBearerAuthExceptionDetails,
)
from mcpauth.types import (
    AuthInfo,
    ResourceServerConfig,
    ResourceServerMetadata,
)
from mcpauth.utils import create_resource_metadata_endpoint, fetch_server_config
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .config import Settings
from .errors import ErrorCode

RESOURCE_NAME = "Nexova Company Tools"


def build_auth(
    settings: Settings, *, server_config: AuthServerConfig | None = None
) -> MCPAuth:
    """Create the ``mcpauth`` resource server configuration.

    ``server_config`` is injectable so tests can avoid the network discovery
    call. In production the OIDC provider metadata is fetched from
    ``MCP_AUTH_ISSUER`` at startup, which fails fast on misconfiguration.
    """

    if server_config is None:
        server_config = _discover_server_config(settings)

    metadata = ResourceServerMetadata(
        resource=settings.resource_url,
        authorization_servers=[server_config],
        scopes_supported=list(settings.scopes_supported),
        resource_name=RESOURCE_NAME,
        resource_documentation=settings.documentation_url,
        bearer_methods_supported=["header"],
    )
    return MCPAuth(
        protected_resources=[ResourceServerConfig(metadata=metadata)]
    )


def _discover_server_config(settings: Settings) -> AuthServerConfig:
    """Fetch OIDC metadata, retrying while Keycloak is still starting up."""

    attempts = max(1, settings.discovery_attempts)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fetch_server_config(settings.issuer, AuthServerType.OIDC)
        except Exception as error:  # noqa: BLE001 - retried, then re-raised
            last_error = error
            if attempt < attempts:
                time.sleep(settings.discovery_delay_seconds)
    assert last_error is not None
    raise last_error


def build_bearer_middleware(
    auth: MCPAuth,
    settings: Settings,
    *,
    verify: Callable[[str], AuthInfo] | None = None,
) -> type[BaseHTTPMiddleware]:
    """Build the mcpauth bearer middleware for the MCP resource.

    Authentication is enforced globally (no valid token -> 401). Per-tool
    authorization is enforced by ``ScopeEnforcementMiddleware`` so different
    tools can require different scopes.
    """

    return auth.bearer_auth_middleware(
        verify or "jwt",
        resource=settings.resource_url,
        audience=settings.effective_audience,
        required_scopes=None,
        show_error_details=settings.show_auth_error_details,
    )


def current_auth_info(auth: MCPAuth) -> AuthInfo | None:
    """Return the verified auth context for the current request, if any."""

    return auth.auth_info


def require_scopes(auth: MCPAuth, required: Sequence[str]) -> AuthInfo:
    """Return the verified auth info or raise a documented mcpauth error.

    This is the in-tool defence-in-depth check; the HTTP 403 is emitted earlier
    by ``ScopeEnforcementMiddleware`` for ``tools/call`` requests.
    """

    info = auth.auth_info
    if info is None:
        raise MCPAuthBearerAuthException(
            BearerAuthExceptionCode.MISSING_BEARER_TOKEN
        )
    missing = [scope for scope in required if scope not in info.scopes]
    if missing:
        raise MCPAuthBearerAuthException(
            BearerAuthExceptionCode.MISSING_REQUIRED_SCOPES,
            cause=MCPAuthBearerAuthExceptionDetails(missing_scopes=missing),
        )
    return info


class ScopeEnforcementMiddleware:
    """Reject a ``tools/call`` with HTTP 403 before the tool runs.

    Authentication already happened in the outer mcpauth bearer middleware,
    which populated the auth context var. This pure-ASGI middleware parses the
    JSON-RPC body, looks up the tool's required scopes, and returns a distinct
    ``insufficient_scope`` 403 when the token lacks them. It replays the body to
    the downstream app unchanged and never inspects or logs the token itself.
    """

    def __init__(
        self,
        app: Any,
        *,
        mcp_auth: MCPAuth,
        tool_scopes: Mapping[str, Iterable[str]] | None = None,
        resource: str | None = None,
    ) -> None:
        self.app = app
        self._auth = mcp_auth
        self._tool_scopes = {
            name: tuple(scopes) for name, scopes in (tool_scopes or {}).items()
        }
        self._resource = resource

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        info = self._auth.auth_info
        if info is None:
            await _send_auth_error(
                scope,
                receive,
                send,
                status_code=401,
                code=ErrorCode.UNAUTHENTICATED,
                message="A valid OAuth access token is required.",
                resource=self._resource,
            )
            return

        if scope.get("method") == "POST":
            body, messages = await _read_body(receive)
            tool = _requested_tool(body)
            required = self._tool_scopes.get(tool) if tool else None
            if required:
                missing = [scope_name for scope_name in required if scope_name not in info.scopes]
                if missing:
                    await _send_auth_error(
                        scope,
                        receive,
                        send,
                        status_code=403,
                        code=ErrorCode.INSUFFICIENT_SCOPE,
                        message=(
                            f"The tool '{tool}' requires scope(s): "
                            + ", ".join(required)
                            + "."
                        ),
                        resource=self._resource,
                        details={"missing_scopes": missing, "tool": tool},
                    )
                    return

            queue = list(messages)

            async def replay_receive() -> Any:
                if queue:
                    return queue.pop(0)
                return await receive()

            await self.app(scope, replay_receive, send)
            return

        await self.app(scope, receive, send)


async def _read_body(receive: Any) -> tuple[bytes, list[Any]]:
    """Read and buffer the request body while preserving the ASGI messages."""

    messages: list[Any] = []
    chunks: list[bytes] = []
    while True:
        message = await receive()
        messages.append(message)
        if message.get("type") == "http.disconnect":
            break
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    return b"".join(chunks), messages


def _requested_tool(body: bytes) -> str | None:
    """Extract ``params.name`` from a JSON-RPC ``tools/call`` request."""

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("method") != "tools/call":
        return None
    params = payload.get("params")
    if not isinstance(params, dict):
        return None
    name = params.get("name")
    return name if isinstance(name, str) and name else None


async def _send_auth_error(
    scope: Any,
    receive: Any,
    send: Any,
    *,
    status_code: int,
    code: ErrorCode,
    message: str,
    resource: str | None,
    details: Mapping[str, Any] | None = None,
) -> None:
    response = _auth_error(
        status_code=status_code,
        code=code,
        message=message,
        resource=resource,
        details=details,
    )
    await response(scope, receive, send)


def _auth_error(
    *,
    status_code: int,
    code: ErrorCode,
    message: str,
    resource: str | None,
    details: Mapping[str, Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "error": code.value,
        "error_description": message,
    }
    if details:
        body.update(details)

    headers: dict[str, str] = {}
    if status_code == 401:
        challenge = "Bearer"
        if resource:
            challenge += (
                f', resource_metadata="{create_resource_metadata_endpoint(resource)}"'
            )
        headers["WWW-Authenticate"] = challenge

    return JSONResponse(status_code=status_code, content=body, headers=headers)


__all__ = [
    "RESOURCE_NAME",
    "ScopeEnforcementMiddleware",
    "build_auth",
    "build_bearer_middleware",
    "current_auth_info",
    "require_scopes",
]
