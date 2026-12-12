"""FastMCP + Starlette application for the Nexova company-tools MCP server.

Topology (mirrors mcpauth's supported resource-server layout):

* ``/`` (Mount)      -> FastMCP Streamable HTTP app at ``/mcp``, protected by
  the mcpauth bearer middleware and the per-tool scope middleware.
* ``/.well-known/oauth-protected-resource/...`` -> Protected Resource Metadata
  served by mcpauth so MCP clients can discover the authorization server.
* ``/health``         -> unauthenticated liveness probe for Compose/Codespaces.

Tools:

* ``whoami`` (no scope) — verify authentication/discovery.
* ``create_incident`` / ``get_incident_status`` / ``update_incident_status`` —
  manage the real Incidents Manager (``incidents:write`` / ``incidents:read``).
* ``query_inventory`` — read-only inventory (``inventory:read``); any write
  attempt is explicitly rejected.
"""

from __future__ import annotations

import contextlib
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from . import __version__
from .auth import (
    ScopeEnforcementMiddleware,
    build_auth,
    build_bearer_middleware,
)
from .clients.incidents import IncidentsClient
from .clients.inventory import InventoryClient
from .config import Settings
from .errors import ErrorCode, ToolError, ok_payload
from .logging import configure_logging, logged_tool
from .tools import incidents as incident_tools
from .tools import inventory as inventory_tools

DEFAULT_ALLOWED_HOSTS = (
    "localhost:*",
    "127.0.0.1:*",
    "[::1]:*",
    "mcp-server:*",
)
DEFAULT_ALLOWED_ORIGINS = (
    "https://www.mcpplayground.tech",
    "https://mcpplayground.tech",
    "http://localhost:*",
    "https://localhost:*",
)

SERVER_NAME = "Nexova Company Tools"
SERVER_INSTRUCTIONS = (
    "Nexova company tools. Manage Incidents Manager tickets (create, read "
    "status, update status through the lifecycle endpoint) and query inventory "
    "read-only. Every tool requires a valid OAuth 2.1 access token; each tool "
    "additionally requires its documented scope. Inventory is read-only by "
    "design: write operations are explicitly rejected."
)


def make_whoami(auth: Any):
    """Return the raw ``whoami`` implementation (unit-testable without MCP)."""

    def whoami() -> dict[str, Any]:
        info = auth.auth_info
        if info is None:
            raise ToolError(
                ErrorCode.UNAUTHENTICATED,
                "A valid OAuth access token is required.",
            )
        return ok_payload(
            {
                "subject": info.subject,
                "client_id": info.client_id,
                "issuer": info.issuer,
                "audience": info.audience,
                "scopes": sorted(info.scopes),
            }
        )

    return whoami


def _transport_security(settings: Settings) -> TransportSecuritySettings:
    """Allow the container/public host and MCP Playground origin.

    FastMCP's DNS-rebinding guard rejects unknown ``Host`` headers with 421.
    The resource URL contributes its netloc (e.g. the Codespaces forwarded
    host); operators can extend the lists via ``MCP_ALLOWED_HOSTS`` /
    ``MCP_ALLOWED_ORIGINS``.
    """

    netloc = urlparse(settings.resource_url).netloc
    hosts = list(settings.allowed_hosts) or list(DEFAULT_ALLOWED_HOSTS)
    if netloc and netloc not in hosts:
        hosts.append(netloc)
    origins = list(settings.allowed_origins) or list(DEFAULT_ALLOWED_ORIGINS)
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=settings.enable_dns_rebinding_protection,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def create_server(
    auth: Any,
    settings: Settings | None = None,
    *,
    incidents_client: Any | None = None,
    inventory_client: Any | None = None,
) -> tuple[FastMCP, dict[str, tuple[str, ...]]]:
    """Register tools and return the FastMCP instance plus its scope map."""

    settings = settings or Settings()
    incidents_client = incidents_client or IncidentsClient.from_settings(settings)
    inventory_client = inventory_client or InventoryClient.from_settings(
        settings,
        auth=getattr(incidents_client, "token_provider", None),
    )

    mcp = FastMCP(
        name=SERVER_NAME,
        instructions=SERVER_INSTRUCTIONS,
        stateless_http=True,
        transport_security=_transport_security(settings),
    )
    tool_scopes: dict[str, tuple[str, ...]] = {}

    def register(
        name: str,
        *,
        description: str,
        scopes: Iterable[str] = (),
    ):
        """Register a tool and record its required scopes for the middleware."""

        tool_scopes[name] = tuple(scopes)

        def decorator(fn):
            wrapped = logged_tool(
                name, required_scopes=scopes, auth_provider=auth
            )(fn)
            # FastMCP reads the docstring/signature (preserved by functools.wraps).
            return mcp.tool(name=name, description=description)(wrapped)

        return decorator

    register(
        name="whoami",
        description=(
            "Return the authenticated caller's subject, OAuth client id, "
            "issuer, audience, and granted scopes. Requires a valid access "
            "token but no specific scope. Use this to verify authentication "
            "and discovery before calling other tools."
        ),
    )(make_whoami(auth))

    register(
        name="create_incident",
        description=(
            "Create a new Nexova Incidents Manager ticket. Requires scope "
            "incidents:write. Provide title, description, category, origin, and "
            "branch using the manager's taxonomy; status is optional and "
            "defaults to open. Returns the created incident."
        ),
        scopes=("incidents:write",),
    )(incident_tools.make_create_incident(incidents_client))

    register(
        name="get_incident_status",
        description=(
            "Read incident status without modifying anything. Requires scope "
            "incidents:read. Pass a ticket UUID, or one or more filters "
            "(status/origin/branch/category) to list matching tickets. Returns "
            "{count, incidents}."
        ),
        scopes=("incidents:read",),
    )(incident_tools.make_get_incident_status(incidents_client))

    register(
        name="update_incident_status",
        description=(
            "Update ONLY an incident's lifecycle status through "
            "PATCH /api/incidents/{id}/status. Requires scope incidents:write. "
            "Allowed moves: open->in_progress|discarded, "
            "in_progress->resolved|discarded; resolved/discarded are final. "
            "Returns the updated incident."
        ),
        scopes=("incidents:write",),
    )(incident_tools.make_update_incident_status(incidents_client))

    register(
        name="query_inventory",
        description=(
            "Read-only inventory lookup by product id/name/SKU/category/office. "
            "Requires scope inventory:read. Inventory cannot be modified: "
            "operation must be 'read', and any write attempt is rejected with "
            "non_read_operation_rejected."
        ),
        scopes=("inventory:read",),
    )(inventory_tools.make_query_inventory(inventory_client))

    return mcp, tool_scopes


def _close_client(client: Any) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        close()


def create_app(
    settings: Settings | None = None,
    *,
    auth: Any | None = None,
    verify: Any | None = None,
    tool_scopes: Mapping[str, Iterable[str]] | None = None,
    incidents_client: Any | None = None,
    inventory_client: Any | None = None,
) -> Starlette:
    """Build the ASGI application.

    ``auth``/``verify``/``tool_scopes``/clients are injectable for hermetic
    tests; in production ``auth`` is created from OIDC discovery and ``verify``
    is the mcpauth JWT verifier.
    """

    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)

    auth = auth or build_auth(settings)
    incidents_client = incidents_client or IncidentsClient.from_settings(settings)
    inventory_client = inventory_client or InventoryClient.from_settings(
        settings,
        auth=getattr(incidents_client, "token_provider", None),
    )

    mcp_server, registered_scopes = create_server(
        auth,
        settings,
        incidents_client=incidents_client,
        inventory_client=inventory_client,
    )

    scopes: dict[str, tuple[str, ...]] = dict(registered_scopes)
    if tool_scopes:
        scopes.update({name: tuple(value) for name, value in tool_scopes.items()})

    bearer = Middleware(build_bearer_middleware(auth, settings, verify=verify))
    scope_middleware = Middleware(
        ScopeEnforcementMiddleware,
        mcp_auth=auth,
        tool_scopes=scopes,
        resource=settings.resource_url,
    )

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        # FastMCP's streamable transport needs its session manager running.
        async with mcp_server.session_manager.run():
            try:
                yield
            finally:
                _close_client(incidents_client)
                _close_client(inventory_client)

    async def health(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "service": "nexova-tools-mcp",
                "version": __version__,
            }
        )

    routes = [
        Route("/health", health, methods=["GET"]),
        *auth.resource_metadata_router().routes,
        Mount(
            "/",
            app=mcp_server.streamable_http_app(),
            middleware=[bearer, scope_middleware],
        ),
    ]

    return Starlette(routes=routes, lifespan=lifespan)


__all__ = [
    "SERVER_INSTRUCTIONS",
    "SERVER_NAME",
    "create_app",
    "create_server",
    "make_whoami",
]
