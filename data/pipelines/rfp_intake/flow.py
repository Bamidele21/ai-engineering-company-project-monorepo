"""Pipeline entrypoint: run the DB-free graph and validate its result."""

from __future__ import annotations

from typing import Any, Callable

from data.pipelines.rfp_intake.departments import DEPARTMENT_IDS
from data.pipelines.rfp_intake.graph import build_graph
from data.pipelines.rfp_intake.llm import get_llm
from data.pipelines.rfp_intake.pdf import compute_readability
from data.pipelines.rfp_intake.text_utils import normalize_markdown


class PipelineResultError(ValueError):
    """The graph finished but its state violates the Part 1 contract."""


def _validate_sections(
    sections: list[dict[str, Any]], routing_plan: dict[str, Any]
) -> None:
    expected = {
        str(task.get("department_id")) for task in routing_plan.get("departments") or []
    }
    actual = {str(section.get("department_id")) for section in sections}
    if actual != expected:
        raise PipelineResultError(
            "Department sections do not match the active routing plan: "
            f"expected {sorted(expected)}, got {sorted(actual)}"
        )


def run_pipeline(
    markdown: str,
    *,
    llm: Any | None = None,
    ticket_id: str = "",
    rfp_id: str = "",
    readability: dict[str, Any] | None = None,
    on_valid_rfp: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run classify -> extract -> orchestrate -> workers -> synthesize.

    ``on_valid_rfp`` is an optional realtime hook fired once after the
    classifier accepts the document and metadata/routing are available, before
    the department workers start. Callback failures never fail the pipeline.
    """

    text = normalize_markdown(markdown)
    if not text:
        raise PipelineResultError("Cannot run RFP intake on an empty document")

    resolved_llm = llm if llm is not None else get_llm()
    metrics = readability if readability is not None else compute_readability(text)
    initial = {
        "ticket_id": ticket_id,
        "rfp_id": rfp_id,
        "markdown": text,
        "readability": metrics,
    }
    final = build_graph(resolved_llm, on_valid_rfp=on_valid_rfp).invoke(initial)

    classification = final.get("classification")
    if not isinstance(classification, dict) or "is_rfp" not in classification:
        raise PipelineResultError("The graph produced no classification verdict")

    if not classification.get("is_rfp"):
        return {
            "is_rfp": False,
            "classification": classification,
            "metadata": None,
            "routing_plan": None,
            "sections": [],
            "synthesis": None,
            "readability": metrics,
        }

    metadata = final.get("metadata")
    routing_plan = final.get("routing_plan")
    synthesis = final.get("synthesis")
    sections = list(final.get("department_sections") or [])
    if not isinstance(metadata, dict) or not metadata:
        raise PipelineResultError("The graph produced no RFP metadata")
    if not isinstance(routing_plan, dict):
        raise PipelineResultError("The graph produced no routing plan")
    if not isinstance(synthesis, dict) or not synthesis:
        raise PipelineResultError("The graph produced no synthesizer payload")
    _validate_sections(sections, routing_plan)

    order = {department_id: index for index, department_id in enumerate(DEPARTMENT_IDS)}
    ordered_sections = sorted(
        sections,
        key=lambda section: order.get(str(section.get("department_id")), len(order)),
    )

    return {
        "is_rfp": True,
        "classification": classification,
        "metadata": metadata,
        "routing_plan": routing_plan,
        "sections": ordered_sections,
        "synthesis": synthesis,
        "readability": metrics,
    }
