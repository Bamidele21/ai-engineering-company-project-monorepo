"""WebSocket chat session domain for the first-line support agent.

The package is intentionally transport-agnostic: ``hub`` owns the in-memory
sessions and the per-session pub/sub channel, ``runner`` drives the agent graph,
and ``router`` adapts both to FastAPI/WebSocket. Importing this package has no
side effects.
"""
