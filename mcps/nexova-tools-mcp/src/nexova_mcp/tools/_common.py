"""Shared argument coercion for MCP tools.

UI clients (including MCP Playground) often serialise unfilled optional fields
as empty strings. Treat those as "not provided" instead of failing schema
validation (e.g. ``product_id=""``).
"""

from __future__ import annotations

from typing import Any


def blank_to_none(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


__all__ = ["blank_to_none"]
