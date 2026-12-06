"""HTTP adapter for the existing Nexova Incidents Manager.

The MCP server is an independent service: it does not import the backend, it
calls the real ``/api/incidents`` endpoints (including the lifecycle-specific
``PATCH /api/incidents/{id}/status``). The manager authenticates with the
application JWT, so this client logs in once with a configured service account
(or uses a static token) and caches the token until near expiry.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx

from ..config import Settings
from ..errors import ErrorCode, ToolError

DEFAULT_TIMEOUT = 5.0
TOKEN_SAFETY_MARGIN_SECONDS = 60


class IncidentsClient:
    """Typed, error-mapped HTTP client for the Incidents Manager."""

    def __init__(
        self,
        base_url: str,
        *,
        service_email: str | None = None,
        service_password: str | None = None,
        service_token: str | None = None,
        login_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        stripped_base = base_url.rstrip("/")
        self._client = httpx.Client(
            base_url=stripped_base,
            timeout=timeout,
            transport=transport,
        )
        # The manager's API and the login endpoint can live on different hosts
        # (incidents on the Inventory API, /auth/login on the Supply Directory
        # API). Default to the API base for standalone use.
        self._login_url = login_url or f"{stripped_base}/auth/login"
        self._service_email = service_email
        self._service_password = service_password
        self._static_token = service_token
        self._token: str | None = service_token
        self._token_expires_at = 0.0
        self._lock = threading.Lock()

    @classmethod
    def from_settings(
        cls, settings: Settings, *, transport: httpx.BaseTransport | None = None
    ) -> "IncidentsClient":
        return cls(
            settings.incidents_api_url,
            service_email=settings.service_email,
            service_password=settings.service_password,
            service_token=settings.service_token,
            login_url=settings.service_login_url,
            timeout=settings.tool_timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "IncidentsClient":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # --- service authentication -------------------------------------------

    def _login(self) -> None:
        if not (self._service_email and self._service_password):
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Incidents service credentials are not configured on the MCP server.",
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
                "Incidents service timed out during service login.",
            ) from error
        except httpx.RequestError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Incidents service is unavailable during service login.",
            ) from error

        if response.status_code != 200:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Incidents service rejected the configured service credentials.",
            )

        payload = self._json(response)
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not token:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Incidents service returned an invalid login response.",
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

    def _service_token(self) -> str:
        if self._static_token:
            return self._static_token
        with self._lock:
            if self._token and time.monotonic() < self._token_expires_at:
                return self._token
            self._login()
            assert self._token is not None
            return self._token

    # --- HTTP -------------------------------------------------------------

    def _send(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        token = self._service_token()
        headers = {"Authorization": f"Bearer {token}"}
        response = self._request(method, path, headers=headers, json=json, params=params)

        if response.status_code == 401 and not self._static_token:
            # The cached token expired or was revoked: refresh once and retry.
            with self._lock:
                self._token = None
                self._login()
                token = self._token
            headers["Authorization"] = f"Bearer {token}"
            response = self._request(
                method, path, headers=headers, json=json, params=params
            )

        return response

    def _request(self, method, path, *, headers, json=None, params=None) -> httpx.Response:
        try:
            return self._client.request(
                method, path, headers=headers, json=json, params=params
            )
        except httpx.TimeoutException as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE, "Incidents service timed out."
            ) from error
        except httpx.RequestError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE, "Incidents service is unavailable."
            ) from error

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Incidents service returned an invalid response.",
            ) from error

    @staticmethod
    def _field_errors(response: httpx.Response) -> list[dict[str, Any]]:
        try:
            payload = response.json()
        except ValueError:
            return []
        if not isinstance(payload, dict):
            return []
        detail = payload.get("detail")
        if isinstance(detail, dict):
            errors = detail.get("errors")
            if isinstance(errors, list):
                return [error for error in errors if isinstance(error, dict)]
        if isinstance(detail, str):
            return [{"message": detail}]
        return []

    def _raise_for_response(
        self,
        response: httpx.Response,
        *,
        default_code: ErrorCode = ErrorCode.VALIDATION_ERROR,
    ) -> None:
        if response.status_code >= 500:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Incidents service is unavailable.",
                {"upstream_status": response.status_code},
            )
        if response.status_code == 404:
            raise ToolError(
                ErrorCode.INCIDENT_NOT_FOUND,
                "No incident was found with that identifier.",
            )
        if response.status_code in (400, 401, 403, 409, 422):
            errors = self._field_errors(response)
            combined = " ".join(
                str(error.get("message", "")) for error in errors
            ).lower()
            if response.status_code in (400, 409) and (
                "cannot move" in combined or "transition" in combined
            ):
                raise ToolError(
                    ErrorCode.INVALID_TRANSITION,
                    "That incident status transition is not allowed.",
                    {"field_errors": errors},
                )
            if response.status_code in (401, 403):
                raise ToolError(
                    ErrorCode.UPSTREAM_UNAVAILABLE,
                    "Incidents service rejected the service account credentials.",
                )
            raise ToolError(
                default_code,
                "The Incidents Manager rejected the request.",
                {"field_errors": errors},
            )
        raise ToolError(
            ErrorCode.UPSTREAM_UNAVAILABLE,
            "Incidents service returned an unexpected response.",
            {"upstream_status": response.status_code},
        )

    # --- operations -------------------------------------------------------

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self._send("POST", "/api/incidents", json=payload)
        if response.status_code not in (200, 201):
            self._raise_for_response(response)
        return self._json(response)

    def get(self, incident_id: str) -> dict[str, Any]:
        response = self._send("GET", f"/api/incidents/{incident_id}")
        if response.status_code != 200:
            self._raise_for_response(response)
        return self._json(response)

    def list(self, **filters: str | None) -> list[dict[str, Any]]:
        params = {name: value for name, value in filters.items() if value is not None}
        response = self._send("GET", "/api/incidents", params=params)
        if response.status_code != 200:
            self._raise_for_response(response)
        payload = self._json(response)
        return payload if isinstance(payload, list) else []

    def update_status(self, incident_id: str, status: str) -> dict[str, Any]:
        """Use the lifecycle endpoint, never a generic PATCH on the resource."""

        response = self._send(
            "PATCH",
            f"/api/incidents/{incident_id}/status",
            json={"status": status},
        )
        if response.status_code != 200:
            self._raise_for_response(response)
        return self._json(response)


__all__ = ["DEFAULT_TIMEOUT", "IncidentsClient"]
