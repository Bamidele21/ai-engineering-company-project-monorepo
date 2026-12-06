"""MCP-backed tool adapters for the support agent.

The graph no longer reads the Incidents Manager or inventory database directly.
It consumes the independent Nexova MCP server through
``langchain-mcp-adapters``, authenticating with a Keycloak client-credentials
token. The typed contracts stay in ``contracts.py`` so the nodes keep their
existing discriminated-result behaviour.

Only the read-only tools are called here:

* ``get_incident_status``
* ``query_inventory``
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from langchain_core.tools import ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient

from .contracts import (
    INCIDENT_SAFE_RECORD_FIELDS,
    INVENTORY_SAFE_RECORD_FIELDS,
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_INVALID_RESPONSE,
    TOOL_NOT_FOUND,
    TOOL_TIMEOUT,
    TOOL_UNAUTHORIZED,
    TOOL_UNAVAILABLE,
    IncidentLookupResult,
    IncidentQuery,
    InventoryLookupResult,
    InventoryQuery,
)

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_MCP_SERVER_URL = "http://localhost:8100/mcp"
_DEFAULT_TOKEN_URL = (
    "http://localhost:8090/realms/nexova/protocol/openid-connect/token"
)
_DEFAULT_CLIENT_ID = "nexova-agent"
_DEFAULT_CLIENT_SECRET = "change-me-agent-secret"
_DEFAULT_SCOPES = "incidents:read inventory:read"
_DEFAULT_TIMEOUT_SECONDS = 10.0
_TOKEN_SAFETY_MARGIN_SECONDS = 60


class McpToolError(Exception):
    """A classified MCP failure with the same outcome vocabulary as the graph."""

    def __init__(self, outcome: str, message: str):
        super().__init__(message)
        self.outcome = outcome
        self.message = message


@dataclass(frozen=True)
class McpAgentConfig:
    server_url: str = _DEFAULT_MCP_SERVER_URL
    token_url: str = _DEFAULT_TOKEN_URL
    client_id: str = _DEFAULT_CLIENT_ID
    client_secret: str = _DEFAULT_CLIENT_SECRET
    scopes: str = _DEFAULT_SCOPES
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls) -> "McpAgentConfig":
        # Load the repository .env read-only; Compose injects the same values.
        try:
            load_dotenv(_REPO_ROOT / ".env")
        except Exception:  # noqa: BLE001 - .env is optional when env vars are set
            pass

        raw_timeout = os.getenv("MCP_AGENT_TIMEOUT_SECONDS", "")
        try:
            timeout = float(raw_timeout) if raw_timeout else _DEFAULT_TIMEOUT_SECONDS
        except ValueError:
            timeout = _DEFAULT_TIMEOUT_SECONDS
        if timeout <= 0:
            timeout = _DEFAULT_TIMEOUT_SECONDS

        return cls(
            server_url=os.getenv("MCP_SERVER_URL", _DEFAULT_MCP_SERVER_URL),
            token_url=os.getenv("MCP_AGENT_TOKEN_URL", _DEFAULT_TOKEN_URL),
            client_id=os.getenv("MCP_AGENT_CLIENT_ID", _DEFAULT_CLIENT_ID),
            client_secret=os.getenv("MCP_AGENT_CLIENT_SECRET", _DEFAULT_CLIENT_SECRET),
            scopes=os.getenv("MCP_AGENT_SCOPES", _DEFAULT_SCOPES),
            timeout_seconds=timeout,
        )


class McpTokenProvider:
    """Synchronous Keycloak client-credentials token cache."""

    def __init__(self, config: McpAgentConfig):
        self._config = config
        self._client = httpx.Client(timeout=config.timeout_seconds)
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def token(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._expires_at:
                return self._token
            self._login()
            assert self._token is not None
            return self._token

    def invalidate(self) -> None:
        with self._lock:
            self._token = None
            self._expires_at = 0.0

    def close(self) -> None:
        self._client.close()

    def _login(self) -> None:
        try:
            response = self._client.post(
                self._config.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._config.client_id,
                    "client_secret": self._config.client_secret,
                    "scope": self._config.scopes,
                },
            )
        except httpx.TimeoutException as error:
            raise McpToolError(
                TOOL_UNAVAILABLE, "Timed out obtaining the MCP access token."
            ) from error
        except httpx.RequestError as error:
            raise McpToolError(
                TOOL_UNAVAILABLE, "Could not reach the MCP authorization server."
            ) from error

        if response.status_code != 200:
            raise McpToolError(
                TOOL_UNAVAILABLE,
                "The MCP authorization server rejected the agent credentials.",
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise McpToolError(
                TOOL_UNAVAILABLE,
                "The MCP authorization server returned an invalid token response.",
            ) from error

        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not token:
            raise McpToolError(
                TOOL_UNAVAILABLE,
                "The MCP authorization server returned an invalid token response.",
            )
        expires_in = payload.get("expires_in") or 3600
        try:
            expires_in = int(expires_in)
        except (TypeError, ValueError):
            expires_in = 3600
        self._token = str(token)
        self._expires_at = time.monotonic() + max(
            30, expires_in - _TOKEN_SAFETY_MARGIN_SECONDS
        )


def _run_async(coro: Any, *, timeout: float) -> Any:
    """Run a coroutine whether or not the caller already has an event loop."""

    async def _with_timeout() -> Any:
        return await asyncio.wait_for(coro, timeout=timeout)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_with_timeout())

    # The graph is sync, but tests or future callers may already be in a loop.
    result: dict[str, Any] = {}

    def _target() -> None:
        try:
            result["value"] = asyncio.run(_with_timeout())
        except BaseException as error:  # noqa: BLE001 - re-raised on the caller
            result["error"] = error

    thread = threading.Thread(target=_target, name="mcp-tool-call", daemon=True)
    thread.start()
    thread.join(timeout + 1)
    if thread.is_alive():
        raise McpToolError(TOOL_TIMEOUT, "MCP tool call timed out.")
    if "error" in result:
        raise result["error"]
    return result.get("value")


def _parse_content(content: Any) -> Any:
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError as error:
            raise McpToolError(
                TOOL_INVALID_RESPONSE, "MCP tool returned non-JSON content."
            ) from error
    if isinstance(content, list):
        texts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                texts.append(block)
        if texts:
            try:
                return json.loads("".join(texts))
            except json.JSONDecodeError as error:
                raise McpToolError(
                    TOOL_INVALID_RESPONSE, "MCP tool returned non-JSON content."
                ) from error
    raise McpToolError(
        TOOL_INVALID_RESPONSE, "MCP tool returned an unsupported content shape."
    )


def _extract_payload(result: Any) -> dict[str, Any]:
    """Normalise the LangChain tool result to the server's ``{ok, data}`` dict."""

    content: Any = result
    artifact: Any = None
    if isinstance(result, tuple) and len(result) == 2:
        content, artifact = result

    structured = (
        getattr(artifact, "structured_content", None)
        if artifact is not None
        else None
    )
    payload = structured if isinstance(structured, dict) else _parse_content(content)

    # Unwrap a possible single-key ``result`` wrapper from the adapter.
    if (
        isinstance(payload, dict)
        and set(payload.keys()) == {"result"}
        and isinstance(payload["result"], dict)
    ):
        payload = payload["result"]

    if not isinstance(payload, dict) or ("ok" not in payload and "data" not in payload):
        raise McpToolError(
            TOOL_INVALID_RESPONSE, "MCP tool returned an unexpected payload."
        )
    return payload


_CODE_RE = re.compile(
    r"\b(unauthenticated|invalid_token|insufficient_scope|validation_error|"
    r"incident_not_found|product_not_found|invalid_transition|"
    r"non_read_operation_rejected|upstream_unavailable|internal_error)\b"
)

_OUTCOME_BY_CODE = {
    "unauthenticated": TOOL_UNAUTHORIZED,
    "invalid_token": TOOL_UNAUTHORIZED,
    "insufficient_scope": TOOL_UNAUTHORIZED,
    "validation_error": TOOL_INVALID_RESPONSE,
    "incident_not_found": TOOL_NOT_FOUND,
    "product_not_found": TOOL_NOT_FOUND,
    "invalid_transition": TOOL_INVALID_RESPONSE,
    "non_read_operation_rejected": TOOL_INVALID_RESPONSE,
    "upstream_unavailable": TOOL_UNAVAILABLE,
    "internal_error": TOOL_UNAVAILABLE,
}


def _translate_tool_exception(error: BaseException) -> McpToolError:
    message = str(error)
    match = _CODE_RE.search(message)
    code = match.group(1) if match else None
    outcome = _OUTCOME_BY_CODE.get(code or "", TOOL_UNAVAILABLE)
    if code is None and "validation error" in message.lower():
        outcome = TOOL_INVALID_RESPONSE
    safe_message = message.strip().replace("\n", " ")[:200]
    return McpToolError(
        outcome, f"{code + ': ' if code else ''}{safe_message}".strip()
    )


class MCPToolCaller:
    """Load tools from the MCP server and invoke them via the adapter."""

    def __init__(
        self,
        config: McpAgentConfig | None = None,
        *,
        token_provider: McpTokenProvider | None = None,
    ):
        self._config = config or McpAgentConfig.from_env()
        self._tokens = token_provider or McpTokenProvider(self._config)

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        limit = timeout if timeout is not None else self._config.timeout_seconds
        last_unauthorized: McpToolError | None = None

        for attempt in range(2):
            token = self._tokens.token()
            try:
                result = _run_async(
                    self._invoke(name, arguments, token), timeout=limit
                )
                return _extract_payload(result)
            except ToolException as error:
                translated = _translate_tool_exception(error)
                if translated.outcome == TOOL_UNAUTHORIZED and attempt == 0:
                    self._tokens.invalidate()
                    last_unauthorized = translated
                    continue
                raise translated from error
            except McpToolError as error:
                if error.outcome == TOOL_UNAUTHORIZED and attempt == 0:
                    self._tokens.invalidate()
                    last_unauthorized = error
                    continue
                raise
            except (asyncio.TimeoutError, TimeoutError) as error:
                raise McpToolError(
                    TOOL_TIMEOUT, "MCP tool call timed out."
                ) from error
            except Exception as error:  # noqa: BLE001 - transport/session failure
                text = str(error).lower()
                if (
                    "401" in text
                    or "unauthorized" in text
                    or "invalid_token" in text
                ) and attempt == 0:
                    self._tokens.invalidate()
                    last_unauthorized = McpToolError(
                        TOOL_UNAUTHORIZED, "The MCP server rejected the agent token."
                    )
                    continue
                raise McpToolError(
                    TOOL_UNAVAILABLE,
                    f"MCP tool call failed ({type(error).__name__}).",
                ) from error

        assert last_unauthorized is not None
        raise last_unauthorized

    async def _invoke(
        self, name: str, arguments: dict[str, Any], token: str
    ) -> Any:
        client = MultiServerMCPClient(
            {
                "nexova": {
                    "transport": "streamable_http",
                    "url": self._config.server_url,
                    "headers": {"Authorization": f"Bearer {token}"},
                    "timeout": self._config.timeout_seconds,
                }
            },
            handle_tool_errors=False,
        )
        tools = await client.get_tools()
        tool = next((candidate for candidate in tools if candidate.name == name), None)
        if tool is None:
            raise McpToolError(
                TOOL_INVALID_RESPONSE,
                f"The MCP server does not expose the '{name}' tool.",
            )
        return await tool.ainvoke(arguments)


_DEFAULT_CALLER: MCPToolCaller | None = None
_DEFAULT_CALLER_LOCK = threading.Lock()


def default_caller() -> MCPToolCaller:
    """Return the process-wide MCP caller (built from env on first use)."""

    global _DEFAULT_CALLER
    with _DEFAULT_CALLER_LOCK:
        if _DEFAULT_CALLER is None:
            _DEFAULT_CALLER = MCPToolCaller(McpAgentConfig.from_env())
        return _DEFAULT_CALLER


def reset_default_caller() -> None:
    global _DEFAULT_CALLER
    with _DEFAULT_CALLER_LOCK:
        _DEFAULT_CALLER = None


def _resolve_caller(caller: Any | None) -> MCPToolCaller:
    return caller if caller is not None else default_caller()


def _safe_error(error: BaseException) -> str:
    message = str(error).strip().replace("\n", " ")
    return f"{type(error).__name__}: {message[:200]}"


def _safe_record(item: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    record: dict[str, Any] = {}
    for name in fields:
        value = item.get(name)
        if name == "id" and value is not None:
            value = str(value)
        record[name] = value
    return record


def _payload_error(payload: Any) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = error.get("code", "error")
            message = error.get("message", "")
            return f"{code}: {message}".strip()
    return "The MCP tool returned an error."


def _incident_result(payload: Any) -> IncidentLookupResult:
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return IncidentLookupResult(
            TOOL_INVALID_RESPONSE, error=_payload_error(payload)
        )
    data = payload.get("data")
    incidents = data.get("incidents") if isinstance(data, dict) else None
    if not isinstance(incidents, list):
        return IncidentLookupResult(
            TOOL_INVALID_RESPONSE, error="Unexpected incident payload."
        )
    records = [
        _safe_record(item, INCIDENT_SAFE_RECORD_FIELDS)
        for item in incidents
        if isinstance(item, dict)
    ]
    if not records:
        return IncidentLookupResult(TOOL_EMPTY)
    return IncidentLookupResult(TOOL_FOUND, records)


def _inventory_result(payload: Any) -> InventoryLookupResult:
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return InventoryLookupResult(
            TOOL_INVALID_RESPONSE, error=_payload_error(payload)
        )
    data = payload.get("data")
    products = data.get("products") if isinstance(data, dict) else None
    if not isinstance(products, list):
        return InventoryLookupResult(
            TOOL_INVALID_RESPONSE, error="Unexpected inventory payload."
        )
    records = [
        _safe_record(item, INVENTORY_SAFE_RECORD_FIELDS)
        for item in products
        if isinstance(item, dict)
    ]
    if not records:
        return InventoryLookupResult(TOOL_EMPTY)
    return InventoryLookupResult(TOOL_FOUND, records)


def lookup_incident(
    query: IncidentQuery | dict[str, Any] | None,
    *,
    caller: Any | None = None,
    deadline: float | None = None,
) -> IncidentLookupResult:
    """Read incident status through the MCP server; never raises."""

    if not isinstance(query, IncidentQuery):
        query = IncidentQuery.from_mapping(query)
    if not query.has_lookup:
        return IncidentLookupResult(
            TOOL_INVALID_RESPONSE,
            error="a ticket UUID or at least one supported filter is required",
        )

    arguments = (
        {"incident_id": query.incident_id}
        if query.incident_id is not None
        else dict(query.filters)
    )
    try:
        payload = _resolve_caller(caller).call_tool(
            "get_incident_status", arguments, timeout=deadline
        )
    except McpToolError as error:
        return IncidentLookupResult(error.outcome, error=error.message)
    except Exception as error:  # noqa: BLE001 - honest fallback
        return IncidentLookupResult(TOOL_UNAVAILABLE, error=_safe_error(error))
    return _incident_result(payload)


def lookup_inventory(
    query: InventoryQuery | dict[str, Any] | None,
    *,
    caller: Any | None = None,
    deadline: float | None = None,
) -> InventoryLookupResult:
    """Read inventory through the MCP server; never raises."""

    if not isinstance(query, InventoryQuery):
        query = InventoryQuery.from_mapping(query)
    if not query.has_lookup:
        return InventoryLookupResult(
            TOOL_INVALID_RESPONSE,
            error="a product name, SKU, id, or supported filter is required",
        )

    arguments = {
        key: value
        for key, value in {
            "product_id": query.product_id,
            "name": query.name,
            "sku": query.sku,
            "category": query.category,
            "office": query.office,
        }.items()
        if value is not None
    }
    try:
        payload = _resolve_caller(caller).call_tool(
            "query_inventory", arguments, timeout=deadline
        )
    except McpToolError as error:
        return InventoryLookupResult(error.outcome, error=error.message)
    except Exception as error:  # noqa: BLE001 - honest fallback
        return InventoryLookupResult(TOOL_UNAVAILABLE, error=_safe_error(error))
    return _inventory_result(payload)


__all__ = [
    "McpAgentConfig",
    "McpTokenProvider",
    "McpToolError",
    "MCPToolCaller",
    "default_caller",
    "lookup_incident",
    "lookup_inventory",
    "reset_default_caller",
]
