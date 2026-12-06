"""Read-only inventory tool exposed over MCP.

Inventory is read-only by design. The tool has no write parameters, and it
explicitly rejects any ``operation`` other than ``read`` with a structured
``non_read_operation_rejected`` error instead of silently ignoring it.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator, Field

from ..clients.inventory import InventoryClient
from ..errors import ErrorCode, ToolError, ok_payload
from ._common import blank_to_none

READ_OPERATION = "read"

# Mirrors the inventory API's supported literals (see Inventory-API/models.py
# and the agent's read-only inventory tool).
INVENTORY_CATEGORIES = ("training_kit", "certification", "onboarding_equipment")
INVENTORY_OFFICES = ("Valencia", "Miami")


def _choice(name: str, value: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ToolError(
            ErrorCode.VALIDATION_ERROR,
            f"{name} must be one of: {', '.join(allowed)}.",
            {"field": name, "allowed": list(allowed), "received": value},
        )
    return value


def _canonical_office(value: str | None) -> str | None:
    if value is None:
        return None
    for office in INVENTORY_OFFICES:
        if office.lower() == value.strip().lower():
            return office
    return value.strip()


def _matches(
    product: dict[str, Any],
    *,
    name: str | None,
    sku: str | None,
    category: str | None,
    office: str | None,
) -> bool:
    if sku is not None:
        if str(product.get("sku") or "").lower() != sku.lower():
            return False
    if name is not None:
        if name.lower() not in str(product.get("name") or "").lower():
            return False
    if category is not None:
        if str(product.get("category") or "").lower() != category.lower():
            return False
    if office is not None:
        if str(product.get("office") or "").lower() != office.lower():
            return False
    return True


def make_query_inventory(client: InventoryClient):
    """Build the read-only ``query_inventory`` tool."""

    def query_inventory(
        product_id: Annotated[
            int | None,
            BeforeValidator(blank_to_none),
            Field(description="Exact inventory product id to read."),
        ] = None,
        name: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(description="Case-insensitive substring of the product name."),
        ] = None,
        sku: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(description="Exact product SKU (case-insensitive)."),
        ] = None,
        category: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(
                description=(
                    "Filter by category. One of: "
                    + ", ".join(INVENTORY_CATEGORIES)
                    + "."
                )
            ),
        ] = None,
        office: Annotated[
            str | None,
            BeforeValidator(blank_to_none),
            Field(
                description=(
                    "Filter by office. One of: " + ", ".join(INVENTORY_OFFICES) + "."
                )
            ),
        ] = None,
        operation: Annotated[
            str,
            Field(
                description=(
                    "Must be 'read'. Inventory is read-only; any other value "
                    "(write/update/delete/set) is explicitly rejected."
                )
            ),
        ] = READ_OPERATION,
    ) -> dict[str, Any]:
        """Query inventory stock, read-only.

        Requires scope ``inventory:read``. Returns product records with current
        stock and the minimum threshold. There is no write capability: passing
        ``operation`` other than ``read`` returns ``non_read_operation_rejected``
        (405) and performs no HTTP request. An unknown product id returns
        ``product_not_found``; an empty filter result is honest, not an inferred
        quantity.
        """

        normalized_operation = (str(operation or "").strip().lower() or READ_OPERATION)
        if normalized_operation != READ_OPERATION:
            raise ToolError(
                ErrorCode.NON_READ_OPERATION_REJECTED,
                "Inventory is read-only. This server cannot modify stock; use "
                "the inventory manager's inbound/outbound order endpoints instead.",
                {
                    "requested_operation": str(operation),
                    "allowed_operations": [READ_OPERATION],
                },
            )

        if product_id is not None and product_id < 0:
            raise ToolError(
                ErrorCode.VALIDATION_ERROR,
                "product_id must be a non-negative integer.",
                {"product_id": product_id},
            )

        if category is not None:
            category = category.strip().lower()
            _choice("category", category, INVENTORY_CATEGORIES)
        office = _canonical_office(office)
        if office is not None:
            _choice("office", office, INVENTORY_OFFICES)

        if product_id is not None:
            product = client.get_product(product_id)
            if product is None:
                raise ToolError(
                    ErrorCode.PRODUCT_NOT_FOUND,
                    "No inventory product was found with that id.",
                    {"product_id": product_id},
                )
            return ok_payload({"count": 1, "products": [product]})

        products = client.list_products()
        matching = [
            product
            for product in products
            if _matches(
                product,
                name=name,
                sku=sku,
                category=category,
                office=office,
            )
        ]
        return ok_payload({"count": len(matching), "products": matching})

    return query_inventory


__all__ = [
    "INVENTORY_CATEGORIES",
    "INVENTORY_OFFICES",
    "READ_OPERATION",
    "make_query_inventory",
]
