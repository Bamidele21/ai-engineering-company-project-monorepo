"""Graph tools for the Nexova support agent.

The agent consumes the independent MCP server through ``mcp_tools``; the
transport-free typed queries/results live in ``contracts``. The previous
in-process readers have been removed so there is exactly one path to the
Incidents Manager and inventory data.
"""

from __future__ import annotations

from . import contracts, mcp_tools

__all__ = ["contracts", "mcp_tools"]
