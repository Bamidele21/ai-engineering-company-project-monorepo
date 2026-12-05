"""Capture live Sprint 2 evidence traces into committed fixtures.

Run from ``backrooms/services`` with the real environment available:

    uv run python -m services.support_agent.capture

The incident tool reads the *real* incident manager; E5/E8 use an actual UUID
from the live database. E7 deliberately forces a controlled timeout so the
trace records the honest fallback. The sanitized JSON exports feed the offline
evals and double as PR evidence. The full queryable traces live in LangSmith.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from .graph import build_graph
from .tools import incidents as incident_tool
from .tools import inventory as inventory_tool
from .tracing import evidence_dir, run_graph, write_trace_json

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FIXTURES_DIR = _REPO_ROOT / "tests" / "pipelines" / "fixtures" / "agent_traces"

# ``database`` (the Inventory-API SQL engine) lives in a sibling app root that
# is put on the path by the running API. Standalone capture must add it too.
_INVENTORY_ROOT = Path(__file__).resolve().parents[1] / "Inventory-API"
if str(_INVENTORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_INVENTORY_ROOT))

_SPRINT1_SCENARIOS: tuple[tuple[str, str], ...] = (
    (
        "e1_grounded_price.json",
        "How much does an 8-week corporate training programme cost for up to 15 people?",
    ),
    (
        "e2_policy_guardrail.json",
        "Can you offer a headhunting fee below 22%?",
    ),
    (
        "e3_no_knowledge.json",
        "What is the capital of France?",
    ),
    (
        "e4_invalid_input.json",
        "   ",
    ),
)


def _pick_live_incident() -> dict[str, Any] | None:
    """Read the newest real incident so E5/E8 reference an actual UUID."""

    try:
        from database import engine
        from sqlmodel import Session

        from services.incidents.service import list_incidents

        with Session(engine) as session:
            rows = list_incidents(session)
    except Exception as error:  # noqa: BLE001 - reported by the caller
        print(f"  [warn] could not read a live incident: {error}")
        return None

    if not rows:
        print("  [warn] the incident manager has no incidents to capture")
        return None
    incident = rows[0]
    return {
        "id": str(incident.id),
        "status": incident.status,
        "category": incident.category,
    }


def _capture(graph, filename: str, question: str, *, tags: list[str]) -> None:
    result = run_graph(graph, question, tags=tags)
    fixture_path = write_trace_json(result.trace, _FIXTURES_DIR / filename)
    evidence_path = write_trace_json(result.trace, evidence_dir() / filename)
    print(f"{filename}: outcome={result.outcome} route={result.trace.get('route')}")
    print(f"  fixture={fixture_path}")
    print(f"  evidence={evidence_path}")
    print(f"  answer={result.answer[:220]}")


def _live_products():
    """Return (in-stock, low-stock) products with unique names from the DB."""

    try:
        from database import engine
        from models import Asset
        from routers.inventory import _stock_map, _to_asset_read
        from sqlmodel import Session, select

        with Session(engine) as session:
            assets = session.exec(select(Asset).order_by(Asset.id)).all()
            stock = _stock_map(session)
            products = [
                _to_asset_read(asset, stock.get(asset.id, 0)) for asset in assets
            ]
    except Exception as error:  # noqa: BLE001 - reported by the caller
        print(f"  [warn] could not read live inventory: {error}")
        return None, None

    if not products:
        print("  [warn] the inventory manager has no products to capture")
        return None, None

    counts: dict[str, int] = {}
    for product in products:
        counts[product.name] = counts.get(product.name, 0) + 1
    unique = [product for product in products if counts[product.name] == 1]

    in_stock = next(
        (product for product in unique if product.current_stock > product.min_stock),
        None,
    )
    low_stock = next(
        (product for product in unique if product.current_stock <= product.min_stock),
        None,
    )
    return in_stock, low_stock


def main(argv: list[str] | None = None) -> int:
    # Load the repository .env (read-only) before touching the incident DB so
    # the capture works from any working directory, exactly like the API does.
    from dotenv import load_dotenv

    load_dotenv(_REPO_ROOT / ".env")

    graph = build_graph(checkpointer=MemorySaver())

    for filename, question in _SPRINT1_SCENARIOS:
        _capture(
            graph,
            filename,
            question,
            tags=["sprint1-evidence", filename.removesuffix(".json")],
        )

    incident = _pick_live_incident()

    # E6 (RAG only) and E9 (clarification) need no live incident row.
    _capture(
        graph,
        "e6_rag_only.json",
        "What is Nexova's standard headhunting fee?",
        tags=["sprint2-evidence", "e6-rag-only"],
    )
    _capture(
        graph,
        "e9_clarification.json",
        "What is the status of ticket 482?",
        tags=["sprint2-evidence", "e9-clarification"],
    )

    if incident is not None:
        incident_id = incident["id"]
        _capture(
            graph,
            "e5_tool_only.json",
            f"What is the current status of incident {incident_id}?",
            tags=["sprint2-evidence", "e5-tool-only"],
        )
        _capture(
            graph,
            "e8_both_sources.json",
            (
                f"What is the status of incident {incident_id}, and what is the "
                "minimum support outsourcing contract?"
            ),
            tags=["sprint2-evidence", "e8-both-sources"],
        )

        # E7: controlled timeout. Force the real tool reader to overrun a tiny
        # deadline so the trace records the honest fallback path.
        original_reader = incident_tool._default_reader
        original_deadline = incident_tool.tool_deadline

        def slow_reader(query):  # noqa: ANN001 - matches the reader signature
            time.sleep(0.5)
            return original_reader(query)

        incident_tool._default_reader = slow_reader
        incident_tool.tool_deadline = lambda: 0.05
        try:
            _capture(
                graph,
                "e7_tool_failure.json",
                f"What is the current status of incident {incident_id}?",
                tags=["sprint2-evidence", "e7-tool-failure"],
            )
        finally:
            incident_tool._default_reader = original_reader
            incident_tool.tool_deadline = original_deadline

    in_stock, low_stock = _live_products()

    if in_stock is not None:
        _capture(
            graph,
            "e10_inventory_only.json",
            f"Do we have stock of the {in_stock.name}?",
            tags=["sprint2-evidence", "e10-inventory-only"],
        )
        _capture(
            graph,
            "e13_rag_inventory.json",
            (
                "What is the minimum customer support outsourcing contract, and "
                f"do we have the {in_stock.name} in stock?"
            ),
            tags=["sprint2-evidence", "e13-rag-inventory"],
        )

        # E12: controlled inventory timeout, mirroring E7.
        original_reader = inventory_tool._default_reader
        original_deadline = inventory_tool.tool_deadline

        def slow_inventory_reader(query):  # noqa: ANN001
            time.sleep(0.5)
            return original_reader(query)

        inventory_tool._default_reader = slow_inventory_reader
        inventory_tool.tool_deadline = lambda: 0.05
        try:
            _capture(
                graph,
                "e12_inventory_failure.json",
                f"Do we have stock of the {in_stock.name}?",
                tags=["sprint2-evidence", "e12-inventory-failure"],
            )
        finally:
            inventory_tool._default_reader = original_reader
            inventory_tool.tool_deadline = original_deadline

    if low_stock is not None:
        _capture(
            graph,
            "e11_low_stock.json",
            (
                f"How many {low_stock.name} do we have in "
                f"{low_stock.office}?"
            ),
            tags=["sprint2-evidence", "e11-low-stock"],
        )

    print("Capture complete. Regenerate eval output with the pytest command.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
