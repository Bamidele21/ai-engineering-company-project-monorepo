"""Baseline HTTP response headers shared by the FastAPI applications.

These are deliberately conservative and do not change application behaviour:

* ``X-Content-Type-Options`` stops MIME sniffing of API responses.
* ``X-Frame-Options`` and ``frame-ancestors`` block framing of HTML docs.
* ``Referrer-Policy`` keeps API URLs out of cross-origin referers.
* ``Permissions-Policy`` disables device APIs the services never use.
* HSTS is opt-in (``ENABLE_HSTS=1``) because development runs over HTTP; a
  production reverse proxy terminating TLS should enable it.

A strict Content-Security-Policy belongs to the Next.js frontends (which need
a nonce-aware policy for their inline bootstrap); it is tracked as a residual
hardening item in the OWASP report rather than set here where it would only
apply to ``/docs``.
"""

from __future__ import annotations

import os

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_HSTS_VALUE = "max-age=31536000; includeSubDomains"


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach the baseline headers to every response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        if _truthy(os.getenv("ENABLE_HSTS")):
            response.headers.setdefault(
                "Strict-Transport-Security", _HSTS_VALUE
            )
        return response


__all__ = ["SecurityHeadersMiddleware"]
