"""Graph nodes for RFP intake. No database access happens here."""

from __future__ import annotations

from typing import Any, Callable

from langgraph.types import Send

from data.pipelines.rfp_intake.classifier import classify_document
from data.pipelines.rfp_intake.metadata import extract_metadata
from data.pipelines.rfp_intake.orchestrator import plan_departments
from data.pipelines.rfp_intake.state import (
    OUTCOME_CLASSIFIED,
    OUTCOME_DISCARDED,
    OUTCOME_METADATA,
    OUTCOME_ORCHESTRATED,
    OUTCOME_SYNTHESIZED,
)
from data.pipelines.rfp_intake.synthesizer import synthesize
from data.pipelines.rfp_intake.workers import run_department_worker


def make_nodes(llm: Any) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
    """Build node callables around an injected JSON LLM."""

    def classify(state: dict[str, Any]) -> dict[str, Any]:
        classification = classify_document(str(state["markdown"]), llm)
        return {"classification": classification, "outcome": OUTCOME_CLASSIFIED}

    def discard(state: dict[str, Any]) -> dict[str, Any]:
        return {"outcome": OUTCOME_DISCARDED}

    def extract_metadata_node(state: dict[str, Any]) -> dict[str, Any]:
        metadata = extract_metadata(
            str(state["markdown"]), dict(state["classification"]), llm
        )
        return {"metadata": metadata, "outcome": OUTCOME_METADATA}

    def orchestrate(state: dict[str, Any]) -> dict[str, Any]:
        metadata = dict(state["metadata"])
        routing_plan = plan_departments(
            str(state["markdown"]),
            metadata,
            dict(state["classification"]),
            llm,
        )
        metadata["departments_needed"] = [
            task["department_id"] for task in routing_plan["departments"]
        ]
        return {
            "routing_plan": routing_plan,
            "metadata": metadata,
            "outcome": OUTCOME_ORCHESTRATED,
        }

    def department_worker(state: dict[str, Any]) -> dict[str, Any]:
        section = run_department_worker(
            dict(state["department"]), dict(state["metadata"]), llm
        )
        # Only the reducer key may be written by parallel branches.
        return {"department_sections": [section]}

    def synthesize_node(state: dict[str, Any]) -> dict[str, Any]:
        synthesis = synthesize(
            dict(state["metadata"]),
            list(state.get("department_sections") or []),
            dict(state.get("routing_plan") or {}),
            llm,
        )
        return {"synthesis": synthesis, "outcome": OUTCOME_SYNTHESIZED}

    return {
        "classify": classify,
        "discard": discard,
        "extract_metadata": extract_metadata_node,
        "orchestrate": orchestrate,
        "department_worker": department_worker,
        "synthesize": synthesize_node,
    }


def route_after_classify(state: dict[str, Any]) -> str:
    classification = state.get("classification") or {}
    return "extract_metadata" if classification.get("is_rfp") else "discard"


def fan_out_departments(state: dict[str, Any]) -> str | list[Send]:
    """Map-reduce fan-out; zero departments routes straight to the synthesizer."""

    tasks = list((state.get("routing_plan") or {}).get("departments") or [])
    if not tasks:
        return "synthesize"
    return [
        Send(
            "department_worker",
            {
                "ticket_id": state.get("ticket_id", ""),
                "metadata": state.get("metadata", {}),
                "department": task,
                "extracts": list(task.get("extracts") or []),
            },
        )
        for task in tasks
    ]
