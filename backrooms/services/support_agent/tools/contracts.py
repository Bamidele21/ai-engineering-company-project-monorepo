"""Transport-free contracts shared by routing, nodes, tracing, and the MCP adapter.

These types used to live inside the direct in-process tools. They are now
independent of any transport so the agent can consume the MCP server without
keeping a second path to the Incidents Manager or inventory database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# --- discriminated tool outcomes -----------------------------------------

TOOL_FOUND = "found"
TOOL_EMPTY = "empty"
TOOL_NOT_FOUND = "not_found"
TOOL_TIMEOUT = "timeout"
TOOL_UNAUTHORIZED = "unauthorized"
TOOL_UNAVAILABLE = "unavailable"
TOOL_INVALID_RESPONSE = "invalid_response"

TOOL_OUTCOMES = frozenset(
    {
        TOOL_FOUND,
        TOOL_EMPTY,
        TOOL_NOT_FOUND,
        TOOL_TIMEOUT,
        TOOL_UNAUTHORIZED,
        TOOL_UNAVAILABLE,
        TOOL_INVALID_RESPONSE,
    }
)

DEFAULT_TOOL_TIMEOUT = 5.0

# Incident manager projection that may leave the tool/trace. ``title`` and
# ``description`` are derived from customer text and stay out of traces.
INCIDENT_SAFE_RECORD_FIELDS = (
    "id",
    "status",
    "category",
    "origin",
    "branch",
    "created_at",
    "updated_at",
)

INVENTORY_SAFE_RECORD_FIELDS = (
    "id",
    "name",
    "sku",
    "category",
    "office",
    "programme_id",
    "min_stock",
    "current_stock",
)

INVENTORY_CATEGORIES = ("training_kit", "certification", "onboarding_equipment")
INVENTORY_OFFICES = ("Valencia", "Miami")

FILTER_FIELDS = ("status", "origin", "branch", "category")


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _canonical_office(value: Any) -> str | None:
    cleaned = _clean(value)
    if cleaned is None:
        return None
    for office in INVENTORY_OFFICES:
        if office.lower() == cleaned.lower():
            return office
    return cleaned


# --- incident contracts --------------------------------------------------


@dataclass(frozen=True)
class IncidentQuery:
    """Typed query: a UUID or supported incident filters."""

    incident_id: str | None = None
    status: str | None = None
    origin: str | None = None
    branch: str | None = None
    category: str | None = None

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> "IncidentQuery":
        data = data or {}
        incident_id = data.get("incident_id")
        if incident_id is not None:
            incident_id = str(incident_id).strip() or None
        return cls(
            incident_id=incident_id,
            status=_clean(data.get("status")),
            origin=_clean(data.get("origin")),
            branch=_clean(data.get("branch")),
            category=_clean(data.get("category")),
        )

    @property
    def filters(self) -> dict[str, str]:
        return {
            name: value
            for name in FILTER_FIELDS
            if (value := getattr(self, name))
        }

    @property
    def has_lookup(self) -> bool:
        return bool(self.incident_id or self.filters)

    def to_trace(self) -> dict[str, Any]:
        return {"incident_id": self.incident_id, "filters": self.filters}


@dataclass(frozen=True)
class IncidentLookupResult:
    outcome: str
    records: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome in (TOOL_FOUND, TOOL_EMPTY, TOOL_NOT_FOUND)

    def to_trace(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "count": len(self.records),
            "records": [dict(record) for record in self.records],
            "error": self.error,
        }


# --- inventory contracts -------------------------------------------------


@dataclass(frozen=True)
class InventoryQuery:
    """Typed query: a product id, name, SKU, or supported filters."""

    product_id: int | None = None
    name: str | None = None
    sku: str | None = None
    category: str | None = None
    office: str | None = None

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> "InventoryQuery":
        data = data or {}
        category = _clean(data.get("category"))
        if category is not None:
            category = category.lower()
        return cls(
            product_id=_as_int(data.get("product_id")),
            name=_clean(data.get("name") or data.get("product")),
            sku=_clean(data.get("sku")),
            category=category,
            office=_canonical_office(data.get("office")),
        )

    @property
    def has_lookup(self) -> bool:
        return any(
            value is not None
            for value in (
                self.product_id,
                self.name,
                self.sku,
                self.category,
                self.office,
            )
        )

    def to_trace(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "sku": self.sku,
            "category": self.category,
            "office": self.office,
        }


@dataclass(frozen=True)
class InventoryLookupResult:
    outcome: str
    records: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome in (TOOL_FOUND, TOOL_EMPTY, TOOL_NOT_FOUND)

    def to_trace(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "count": len(self.records),
            "records": [dict(record) for record in self.records],
            "error": self.error,
        }


__all__ = [
    "DEFAULT_TOOL_TIMEOUT",
    "FILTER_FIELDS",
    "INCIDENT_SAFE_RECORD_FIELDS",
    "INVENTORY_CATEGORIES",
    "INVENTORY_OFFICES",
    "INVENTORY_SAFE_RECORD_FIELDS",
    "IncidentLookupResult",
    "IncidentQuery",
    "InventoryLookupResult",
    "InventoryQuery",
    "TOOL_EMPTY",
    "TOOL_FOUND",
    "TOOL_INVALID_RESPONSE",
    "TOOL_NOT_FOUND",
    "TOOL_OUTCOMES",
    "TOOL_TIMEOUT",
    "TOOL_UNAUTHORIZED",
    "TOOL_UNAVAILABLE",
]
