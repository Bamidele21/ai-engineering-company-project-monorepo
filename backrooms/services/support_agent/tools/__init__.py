"""Graph tools for the Nexova support agent.

Each tool has a single responsibility. Sprint 2 ships the read-only incident
lookup; the optional inventory lookup is deferred until the incident gates pass.
"""

from __future__ import annotations

from . import incidents

__all__ = ["incidents"]
