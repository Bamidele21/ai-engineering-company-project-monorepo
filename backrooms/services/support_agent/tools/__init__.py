"""Graph tools for the Nexova support agent.

Each tool has a single responsibility and is read-only:

* ``incidents`` looks up live support tickets.
* ``inventory`` looks up current stock by product.

The graph decides which tool(s), if any, a question needs.
"""

from __future__ import annotations

from . import incidents, inventory

__all__ = ["incidents", "inventory"]
