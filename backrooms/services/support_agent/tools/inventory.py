"""Read-only inventory lookup for the support agent (Sprint 2 stretch).

This is the second single-responsibility tool. It reads the *existing* inventory
manager through its in-process repository layer (``models.Asset`` +
``routers.inventory`` read helpers), never simulated data, and is strictly
read-only. Each call is bounded by an explicit numeric deadline.

It is deliberately separate from the incident tool: one tool looks up tickets,
the other looks up stock. The graph decides which to use.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

DEFAULT_TOOL_DEADLINE = 5.0
DEADLINE_ENV = "AGENT_INVENTORY_TIMEOUT_SECONDS"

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

SAFE_RECORD_FIELDS = (
    "id",
    "name",
    "sku",
    "category",
    "office",
    "programme_id",
    "min_stock",
    "current_stock",
)

CATEGORIES = ("training_kit", "certification", "onboarding_equipment")
OFFICES = ("Valencia", "Miami")


class InventoryToolError(Exception):
    """A transport/reader error with an explicit discriminated ``kind``."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind if kind in TOOL_OUTCOMES else TOOL_UNAVAILABLE


@dataclass(frozen=True)
class InventoryQuery:
    """Typed tool input: a product id, name, SKU, or supported filters."""

    product_id: int | None = None
    name: str | None = None
    sku: str | None = None
    category: str | None = None
    office: str | None = None

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> "InventoryQuery":
        data = data or {}
        product_id = _as_int(data.get("product_id"))
        category = _clean(data.get("category"))
        if category is not None:
            category = category.lower()
        office = _canonical_office(data.get("office"))
        return cls(
            product_id=product_id,
            name=_clean(data.get("name") or data.get("product")),
            sku=_clean(data.get("sku")),
            category=category,
            office=office,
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
    """Discriminated tool output. Records are present only on success."""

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
    for office in OFFICES:
        if office.lower() == cleaned.lower():
            return office
    return cleaned


def tool_deadline() -> float:
    """Return the configured numeric deadline (defaults to 5.0 seconds)."""

    raw = os.getenv(DEADLINE_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_TOOL_DEADLINE
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TOOL_DEADLINE
    return value if value > 0 else DEFAULT_TOOL_DEADLINE


def _validate_query(query: InventoryQuery) -> str | None:
    if not query.has_lookup:
        return "a product name, SKU, id, or supported filter is required"
    if query.product_id is not None and query.product_id < 0:
        return "product_id must be a non-negative integer"
    if query.category is not None and query.category not in CATEGORIES:
        return "category is not a supported inventory category"
    if query.office is not None and query.office not in OFFICES:
        return "office must be Valencia or Miami"
    return None


def _record(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        getter = item.get
    else:
        getter = lambda name, default=None: getattr(item, name, default)  # noqa: E731
    record: dict[str, Any] = {}
    for name in SAFE_RECORD_FIELDS:
        value = getter(name)
        if value is not None:
            value = str(value) if name == "id" else value
        record[name] = value
    return record


def _matches(record: dict[str, Any], query: InventoryQuery) -> bool:
    if query.sku is not None:
        if str(record.get("sku") or "").lower() != query.sku.lower():
            return False
    if query.name is not None:
        if query.name.lower() not in str(record.get("name") or "").lower():
            return False
    if query.category is not None:
        if str(record.get("category") or "").lower() != query.category:
            return False
    if query.office is not None:
        if str(record.get("office") or "").lower() != query.office.lower():
            return False
    return True


def _default_reader(query: InventoryQuery) -> list[Any]:
    """Read the live inventory manager through its repository layer (read-only)."""

    from database import engine
    from models import Asset
    from routers.inventory import _stock_map, _to_asset_read
    from sqlmodel import Session, select

    with Session(engine) as session:
        stock = _stock_map(session)
        if query.product_id is not None:
            asset = session.get(Asset, query.product_id)
            if asset is None:
                return []
            return [_to_asset_read(asset, stock.get(asset.id, 0))]

        assets = session.exec(select(Asset).order_by(Asset.id)).all()
        products = [_to_asset_read(asset, stock.get(asset.id, 0)) for asset in assets]
        return [product for product in products if _matches(_record(product), query)]


def _interpret(query: InventoryQuery, raw: Any) -> InventoryLookupResult:
    records = [_record(item) for item in (raw or [])]
    if records:
        return InventoryLookupResult(TOOL_FOUND, records)
    if query.product_id is not None or query.sku is not None:
        return InventoryLookupResult(TOOL_NOT_FOUND)
    return InventoryLookupResult(TOOL_EMPTY)


def _run_with_deadline(
    reader: Callable[[InventoryQuery], Any],
    query: InventoryQuery,
    deadline: float,
) -> tuple[str, Any]:
    box: dict[str, Any] = {}
    finished = threading.Event()

    def _target() -> None:
        try:
            box["value"] = reader(query)
        except BaseException as error:  # noqa: BLE001 - classified below
            box["error"] = error
        finally:
            finished.set()

    thread = threading.Thread(
        target=_target, name="inventory-lookup", daemon=True
    )
    thread.start()
    thread.join(deadline)

    if not finished.is_set():
        return TOOL_TIMEOUT, None
    if "error" in box:
        raise box["error"]
    return "ok", box.get("value")


def _safe_error(error: BaseException) -> str:
    message = str(error).strip().replace("\n", " ")
    return f"{type(error).__name__}: {message[:200]}"


def lookup_inventory(
    query: InventoryQuery | dict[str, Any] | None,
    *,
    reader: Callable[[InventoryQuery], Any] | None = None,
    deadline: float | None = None,
) -> InventoryLookupResult:
    """Look up stock within an explicit deadline; never raises."""

    if not isinstance(query, InventoryQuery):
        query = InventoryQuery.from_mapping(query)

    problem = _validate_query(query)
    if problem is not None:
        return InventoryLookupResult(TOOL_INVALID_RESPONSE, error=problem)

    reader = reader or _default_reader
    limit = deadline if deadline is not None else tool_deadline()

    try:
        status, raw = _run_with_deadline(reader, query, limit)
    except InventoryToolError as error:
        return InventoryLookupResult(error.kind, error=_safe_error(error))
    except (ValueError, TypeError) as error:
        return InventoryLookupResult(TOOL_INVALID_RESPONSE, error=_safe_error(error))
    except Exception as error:  # noqa: BLE001 - mapped to honest fallback
        return InventoryLookupResult(TOOL_UNAVAILABLE, error=_safe_error(error))

    if status == TOOL_TIMEOUT:
        return InventoryLookupResult(
            TOOL_TIMEOUT, error=f"deadline exceeded after {limit:.1f}s"
        )
    return _interpret(query, raw)


__all__ = [
    "CATEGORIES",
    "DEFAULT_TOOL_DEADLINE",
    "DEADLINE_ENV",
    "InventoryLookupResult",
    "InventoryQuery",
    "InventoryToolError",
    "OFFICES",
    "SAFE_RECORD_FIELDS",
    "TOOL_EMPTY",
    "TOOL_FOUND",
    "TOOL_INVALID_RESPONSE",
    "TOOL_NOT_FOUND",
    "TOOL_OUTCOMES",
    "TOOL_TIMEOUT",
    "TOOL_UNAUTHORIZED",
    "TOOL_UNAVAILABLE",
    "lookup_inventory",
    "tool_deadline",
]
