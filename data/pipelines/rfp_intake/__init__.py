"""Dedicated RFP intake pipeline (Milestone 9, Part 1).

The package is intentionally free of database and service imports so the
classifier, orchestrator, and worker agents can be unit-tested with the
repository-root pytest environment. The backend owns persistence; it imports
this package, never the other way around.
"""
