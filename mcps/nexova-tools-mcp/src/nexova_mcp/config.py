"""Environment-driven configuration for the Nexova MCP server.

No secret is ever written to logs or returned to clients. ``Settings.from_env``
is called once at startup; tests pass an explicit ``Settings`` instance so they
never touch the environment or the network.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

try:
    REPO_ROOT = Path(__file__).resolve().parents[4]
except IndexError:  # installed outside the monorepo layout
    REPO_ROOT = Path.cwd()

# The MCP server reuses the real domain rules in ``packages.shared.incidents``
# (enum values + lifecycle transitions) instead of duplicating them.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_RESOURCE_URL = "http://localhost:8100/mcp"
# Stable logical audience (Keycloak audience mapper). Decoupling it from the
# resource URL lets the same realm/token work on localhost and Codespaces.
DEFAULT_AUDIENCE = "nexova-mcp"
DEFAULT_SCOPES = ("incidents:read", "incidents:write", "inventory:read")


def _as_bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _split_scopes(value: str | None) -> tuple[str, ...]:
    if not value:
        return DEFAULT_SCOPES
    scopes = tuple(part.strip() for part in value.split(",") if part.strip())
    return scopes or DEFAULT_SCOPES


def _split_csv(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _as_float(value: str | None, default: float) -> float:
    try:
        parsed = float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _as_non_negative_float(value: str | None, default: float) -> float:
    try:
        parsed = float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


def _as_int(value: str | None, default: int) -> int:
    try:
        parsed = int(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for the MCP server."""

    resource_url: str = DEFAULT_RESOURCE_URL
    issuer: str = "http://localhost:8090/realms/nexova"
    audience: str | None = DEFAULT_AUDIENCE
    scopes_supported: tuple[str, ...] = field(default_factory=lambda: DEFAULT_SCOPES)
    documentation_url: str | None = None
    show_auth_error_details: bool = False
    # OIDC discovery can race Keycloak startup in Compose; retry before failing.
    discovery_attempts: int = 10
    discovery_delay_seconds: float = 2.0
    # FastMCP DNS-rebinding protection. Defaults are filled in server.py with
    # the container/public host derived from resource_url plus Playground.
    enable_dns_rebinding_protection: bool = True
    allowed_hosts: tuple[str, ...] = ()
    allowed_origins: tuple[str, ...] = ()

    host: str = "0.0.0.0"
    port: int = 8100

    inventory_api_url: str = "http://localhost:8001"
    incidents_api_url: str = "http://localhost:8001"
    # The Incidents Manager is mounted on the Inventory API, but /auth/login is
    # served by the Supply Directory API (8000); both share JWT_SECRET_KEY.
    service_login_url: str = "http://localhost:8000/auth/login"
    service_email: str | None = None
    service_password: str | None = None
    service_token: str | None = None
    tool_timeout_seconds: float = 5.0

    log_level: str = "INFO"

    @property
    def effective_audience(self) -> str:
        """The audience required on access tokens (defaults to the resource)."""

        return self.audience or self.resource_url

    @classmethod
    def from_env(cls) -> "Settings":
        """Load settings from ``.env`` and the process environment."""

        load_dotenv(REPO_ROOT / ".env")
        return cls(
            resource_url=os.getenv("MCP_RESOURCE_URL", DEFAULT_RESOURCE_URL),
            issuer=os.getenv("MCP_AUTH_ISSUER", "http://localhost:8090/realms/nexova"),
            audience=os.getenv("MCP_AUTH_AUDIENCE") or DEFAULT_AUDIENCE,
            scopes_supported=_split_scopes(os.getenv("MCP_SCOPES_SUPPORTED")),
            documentation_url=os.getenv("MCP_DOCUMENTATION_URL") or None,
            show_auth_error_details=_as_bool(
                os.getenv("MCP_SHOW_AUTH_ERROR_DETAILS")
            ),
            discovery_attempts=_as_int(
                os.getenv("MCP_DISCOVERY_ATTEMPTS"), 10
            ),
            discovery_delay_seconds=_as_non_negative_float(
                os.getenv("MCP_DISCOVERY_DELAY_SECONDS"), 2.0
            ),
            enable_dns_rebinding_protection=_as_bool(
                os.getenv("MCP_ENABLE_DNS_REBINDING_PROTECTION", "true")
            ),
            allowed_hosts=_split_csv(os.getenv("MCP_ALLOWED_HOSTS")),
            allowed_origins=_split_csv(os.getenv("MCP_ALLOWED_ORIGINS")),
            host=os.getenv("MCP_HOST", "0.0.0.0"),
            port=int(os.getenv("MCP_PORT", "8100")),
            inventory_api_url=os.getenv(
                "MCP_INVENTORY_API_URL", "http://localhost:8001"
            ),
            incidents_api_url=os.getenv(
                "MCP_INCIDENTS_API_URL", "http://localhost:8001"
            ),
            service_login_url=os.getenv(
                "MCP_SERVICE_LOGIN_URL", "http://localhost:8000/auth/login"
            ),
            service_email=os.getenv("MCP_SERVICE_EMAIL") or None,
            service_password=os.getenv("MCP_SERVICE_PASSWORD") or None,
            service_token=os.getenv("MCP_SERVICE_TOKEN") or None,
            tool_timeout_seconds=_as_float(
                os.getenv("MCP_TOOL_TIMEOUT_SECONDS"), 5.0
            ),
            log_level=os.getenv("MCP_LOG_LEVEL", "INFO"),
        )


__all__ = ["DEFAULT_RESOURCE_URL", "DEFAULT_SCOPES", "REPO_ROOT", "Settings"]
