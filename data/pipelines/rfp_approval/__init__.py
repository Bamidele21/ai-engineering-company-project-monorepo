"""Part 3 — human approval and final document completion.

The package is database- and transport-free; the backend runner owns Celery,
Postgres, and ticket statuses. ``graph``/``flow`` require LangGraph and are
imported only from the backend tests/worker.
"""

from data.pipelines.rfp_approval.arbitration import (
    ARBITER_MARCOS,
    ARBITER_ROBERTO,
    TRIGGERS,
    TRIGGER_CURRENCY,
    TRIGGER_IDS,
    TRIGGER_SLA,
    TRIGGER_TTC,
    arbitration_summary,
    conflicts_for_department,
    detect_conflicts,
    escalation_outcome,
    expected_currency,
    section_facts,
)
from data.pipelines.rfp_approval.decisions import (
    ACTION_APPROVE,
    ACTION_REJECT,
    ACTION_REQUEST_CHANGES,
    ACTIONS,
    DecisionError,
    decision_label,
    next_step,
    normalize_decision,
)
from data.pipelines.rfp_approval.final_document import (
    FINAL_DOCUMENT_SCHEMA,
    FinalDocumentError,
    build_final_document,
)
from data.pipelines.rfp_approval.state import (
    ApprovalState,
    BranchState,
    merge_results,
    merge_trace,
    trace_event,
)

__all__ = [
    "ACTION_APPROVE",
    "ACTION_REJECT",
    "ACTION_REQUEST_CHANGES",
    "ACTIONS",
    "ARBITER_MARCOS",
    "ARBITER_ROBERTO",
    "ApprovalState",
    "BranchState",
    "DecisionError",
    "FINAL_DOCUMENT_SCHEMA",
    "FinalDocumentError",
    "TRIGGERS",
    "TRIGGER_CURRENCY",
    "TRIGGER_IDS",
    "TRIGGER_SLA",
    "TRIGGER_TTC",
    "arbitration_summary",
    "build_final_document",
    "conflicts_for_department",
    "decision_label",
    "detect_conflicts",
    "escalation_outcome",
    "expected_currency",
    "merge_results",
    "merge_trace",
    "next_step",
    "normalize_decision",
    "section_facts",
    "trace_event",
]
