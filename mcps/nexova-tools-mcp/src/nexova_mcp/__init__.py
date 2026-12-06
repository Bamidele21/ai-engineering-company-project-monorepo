"""Nexova company-tools MCP server.

The server exposes Nexova's Incidents Manager and inventory capabilities over
the Model Context Protocol (Streamable HTTP) and is protected as an OAuth 2.1
resource server through ``mcpauth``. See ``server.py`` for the app factory and
``README.md`` for the discovery, scope, and error documentation.
"""

__version__ = "0.1.0"

from .server import create_app, create_server

__all__ = ["create_app", "create_server"]
