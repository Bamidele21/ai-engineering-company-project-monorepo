"""Structured error contract for the Nexova MCP server.

Every tool failure is reported with a stable, documented ``code`` so that an
external MCP client can distinguish authentication, authorization, validation,
domain (incident lifecycle), read-only, and upstream failures without parsing
free text. Authentication responses produced by ``mcpauth`` keep their own
OAuth error codes (``missing_auth_header``, ``invalid_token``, ...) and are
mapped here for documentation and tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    """Stable machine-readable error codes returned by the server."""

    UNAUTHENTICATED = "unauthenticated"
    INVALID_TOKEN = "invalid_token"
    INSUFFICIENT_SCOPE = "insufficient_scope"
    VALIDATION_ERROR = "validation_error"
    INCIDENT_NOT_FOUND = "incident_not_found"
    PRODUCT_NOT_FOUND = "product_not_found"
    INVALID_TRANSITION = "invalid_transition"
    NON_READ_OPERATION_REJECTED = "non_read_operation_rejected"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"
    INTERNAL_ERROR = "internal_error"


# OAuth error codes emitted by mcpauth's bearer middleware, mapped to the
# server's documented taxonomy. Kept explicit so the README and tests agree.
MCPAUTH_CODE_MAP: dict[str, ErrorCode] = {
    "missing_auth_header": ErrorCode.UNAUTHENTICATED,
    "invalid_auth_header_format": ErrorCode.UNAUTHENTICATED,
    "missing_bearer_token": ErrorCode.UNAUTHENTICATED,
    "invalid_token": ErrorCode.INVALID_TOKEN,
    "invalid_issuer": ErrorCode.INVALID_TOKEN,
    "invalid_audience": ErrorCode.INVALID_TOKEN,
    "missing_required_scopes": ErrorCode.INSUFFICIENT_SCOPE,
}


@dataclass
class ToolError(Exception):
    """A tool failure with a stable code and optional structured details.

    ``ToolError`` is raised inside tools and converted by FastMCP into a
    JSON-RPC tool error. ``ScopeEnforcementMiddleware`` catches missing scopes
    earlier and returns a real HTTP 403, so this type is defence in depth for
    direct tool invocation.
    """

    code: ErrorCode
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        # FastMCP turns a raised exception into a tool error whose text is
        # ``str(exc)``; prefixing the stable code keeps it visible to clients.
        return f"{self.code.value}: {self.message}"

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "error": {
                "code": self.code.value,
                "message": self.message,
            },
        }
        if self.details:
            payload["error"]["details"] = self.details
        return payload


def error_payload(
    code: ErrorCode, message: str, details: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build the standard ``{ok: false, error: {...}}`` response body."""

    return ToolError(code=code, message=message, details=details or {}).to_payload()


def ok_payload(data: Any) -> dict[str, Any]:
    """Wrap a successful tool result in the standard envelope."""

    return {"ok": True, "data": data}


def map_mcpauth_code(code: str | None) -> ErrorCode:
    """Map an ``mcpauth`` OAuth error code to the documented taxonomy."""

    return MCPAUTH_CODE_MAP.get(code or "", ErrorCode.UNAUTHENTICATED)


__all__ = [
    "ErrorCode",
    "MCPAUTH_CODE_MAP",
    "ToolError",
    "error_payload",
    "map_mcpauth_code",
    "ok_payload",
]
