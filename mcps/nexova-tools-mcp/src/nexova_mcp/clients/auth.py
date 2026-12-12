"""Shared service-account authentication for backend HTTP clients.

The MCP server authenticates to the Nexova APIs with an application JWT issued
by the Supply Directory API's ``/auth/login`` endpoint. The Incidents Manager
and the inventory API share the same ``JWT_SECRET_KEY``, so one provider can
serve both clients and cache the token until near expiry.
"""

from __future__ import annotations

import threading
import time

import httpx

from ..errors import ErrorCode, ToolError

TOKEN_SAFETY_MARGIN_SECONDS = 60


class ServiceTokenProvider:
    """Logs in once with a configured service account and caches the JWT."""

    def __init__(
        self,
        login_url: str,
        *,
        service_email: str | None = None,
        service_password: str | None = None,
        service_token: str | None = None,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(timeout=timeout, transport=transport)
        self._login_url = login_url
        self._service_email = service_email
        self._service_password = service_password
        self._static_token = service_token
        self._token: str | None = service_token
        self._token_expires_at = 0.0
        self._lock = threading.Lock()

    @property
    def is_static(self) -> bool:
        """True when a static token override is configured (cannot refresh)."""

        return bool(self._static_token)

    def close(self) -> None:
        self._client.close()

    def _login(self) -> None:
        if not (self._service_email and self._service_password):
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Backend service credentials are not configured on the MCP server.",
            )
        try:
            response = self._client.post(
                self._login_url,
                json={
                    "email": self._service_email,
                    "password": self._service_password,
                },
            )
        except httpx.TimeoutException as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Backend service timed out during service login.",
            ) from error
        except httpx.RequestError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Backend service is unavailable during service login.",
            ) from error

        if response.status_code != 200:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Backend service rejected the configured service credentials.",
            )

        payload = self._json(response)
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not token:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Backend service returned an invalid login response.",
            )

        expires_in = payload.get("expires_in") or 3600
        try:
            expires_in = int(expires_in)
        except (TypeError, ValueError):
            expires_in = 3600

        self._token = str(token)
        self._token_expires_at = time.monotonic() + max(
            30, expires_in - TOKEN_SAFETY_MARGIN_SECONDS
        )

    def token(self) -> str:
        """Return a cached token, logging in first when necessary."""

        if self._static_token:
            return self._static_token
        with self._lock:
            if self._token and time.monotonic() < self._token_expires_at:
                return self._token
            self._login()
            assert self._token is not None
            return self._token

    def refresh(self) -> str:
        """Force a new login (used after an upstream 401)."""

        if self._static_token:
            return self._static_token
        with self._lock:
            self._token = None
            self._login()
            assert self._token is not None
            return self._token

    @staticmethod
    def _json(response: httpx.Response):
        try:
            return response.json()
        except ValueError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Backend service returned an invalid login response.",
            ) from error


__all__ = ["ServiceTokenProvider", "TOKEN_SAFETY_MARGIN_SECONDS"]
