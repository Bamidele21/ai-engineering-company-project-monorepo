"""Read-only HTTP adapter for the existing Nexova inventory API.

Only ``GET /inventory/products`` and ``GET /inventory/products/{id}`` are used.
There is deliberately no write method: inventory is read-only by design, and the
tool layer additionally rejects any non-read ``operation`` explicitly.
"""

from __future__ import annotations

from typing import Any

import httpx

from ..config import Settings
from ..errors import ErrorCode, ToolError

DEFAULT_TIMEOUT = 5.0


class InventoryClient:
    """Typed, error-mapped read-only client for the inventory API."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
        )

    @classmethod
    def from_settings(
        cls, settings: Settings, *, transport: httpx.BaseTransport | None = None
    ) -> "InventoryClient":
        return cls(
            settings.inventory_api_url,
            timeout=settings.tool_timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "InventoryClient":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    def _get(self, path: str) -> httpx.Response:
        try:
            response = self._client.get(path)
        except httpx.TimeoutException as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE, "Inventory service timed out."
            ) from error
        except httpx.RequestError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE, "Inventory service is unavailable."
            ) from error

        if response.status_code >= 500:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Inventory service is unavailable.",
                {"upstream_status": response.status_code},
            )
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as error:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Inventory service returned an invalid response.",
            ) from error

    def list_products(self) -> list[dict[str, Any]]:
        response = self._get("/inventory/products")
        if response.status_code != 200:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Inventory service returned an unexpected response.",
                {"upstream_status": response.status_code},
            )
        payload = self._json(response)
        return payload if isinstance(payload, list) else []

    def get_product(self, product_id: int) -> dict[str, Any] | None:
        response = self._get(f"/inventory/products/{product_id}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ToolError(
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "Inventory service returned an unexpected response.",
                {"upstream_status": response.status_code},
            )
        payload = self._json(response)
        return payload if isinstance(payload, dict) else None


__all__ = ["DEFAULT_TIMEOUT", "InventoryClient"]
