"""Traceable, credential-free invocation logging for the MCP server.

Every tool invocation produces exactly one structured log line containing the
tool, the authenticated client, the granted scopes, the outcome, and the
duration. Tokens, passwords, and free-text PII are never logged.
"""

from __future__ import annotations

import functools
import json
import logging
import time
from typing import Any, Callable, Iterable, TypeVar

from .errors import ErrorCode, ToolError

LOGGER_NAME = "nexova.mcp"
logger = logging.getLogger(LOGGER_NAME)

F = TypeVar("F", bound=Callable[..., Any])


def configure_logging(level: str = "INFO") -> None:
    """Attach a single JSON-line handler to the server logger."""

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False


def log_tool_invocation(
    *,
    tool: str,
    subject: str | None = None,
    client_id: str | None = None,
    scopes: Iterable[str] | None = None,
    outcome: str = "ok",
    duration_ms: float = 0.0,
    request_id: str | None = None,
    error: str | None = None,
) -> None:
    """Emit one structured invocation record.

    ``subject`` identifies the calling principal, ``client_id`` identifies the
    OAuth client, and ``outcome`` is either ``ok`` or one of the documented
    ``ErrorCode`` values.
    """

    record: dict[str, Any] = {
        "event": "tool_invocation",
        "tool": tool,
        "client_subject": subject,
        "client_id": client_id,
        "scopes": sorted(scopes or []),
        "outcome": outcome,
        "duration_ms": round(duration_ms, 3),
    }
    if request_id:
        record["request_id"] = request_id
    if error:
        record["error"] = error
    logger.info(json.dumps(record, separators=(",", ":"), sort_keys=True))


def logged_tool(
    tool_name: str,
    *,
    required_scopes: Iterable[str] = (),
    auth_provider: Any = None,
) -> Callable[[F], F]:
    """Wrap a tool so it enforces scopes (defence in depth) and logs once.

    ``ScopeEnforcementMiddleware`` already rejects missing scopes with an HTTP
    403 before the tool runs; this check keeps a direct invocation honest too.
    """

    required = tuple(required_scopes)

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            info = auth_provider.auth_info if auth_provider is not None else None
            subject = getattr(info, "subject", None)
            client_id = getattr(info, "client_id", None)
            scopes = list(getattr(info, "scopes", []) or [])
            outcome = "ok"
            error_code: str | None = None
            try:
                if required:
                    missing = [scope for scope in required if scope not in scopes]
                    if missing or info is None:
                        raise ToolError(
                            ErrorCode.INSUFFICIENT_SCOPE,
                            "The access token does not contain the required scope(s).",
                            {"missing_scopes": missing or list(required)},
                        )
                return fn(*args, **kwargs)
            except ToolError as exc:
                outcome = exc.code.value
                error_code = exc.code.value
                raise
            except Exception:
                outcome = ErrorCode.INTERNAL_ERROR.value
                error_code = ErrorCode.INTERNAL_ERROR.value
                raise
            finally:
                log_tool_invocation(
                    tool=tool_name,
                    subject=subject,
                    client_id=client_id,
                    scopes=scopes,
                    outcome=outcome,
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                    error=error_code,
                )

        return wrapper  # type: ignore[return-value]

    return decorator


__all__ = [
    "LOGGER_NAME",
    "configure_logging",
    "log_tool_invocation",
    "logged_tool",
]
