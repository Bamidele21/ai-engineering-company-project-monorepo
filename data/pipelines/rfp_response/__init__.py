"""Nexova RFP response-generation pipeline (Milestone 9, Part 2).

This package is deliberately database- and service-free: the backend runner
owns persistence and status transitions. Part 1's ``rfp_intake.handoff.v1`` is
the only input; the raw PDF/Markdown is never re-read here.
"""

__all__ = ["__version__"]

__version__ = "1.0.0"
