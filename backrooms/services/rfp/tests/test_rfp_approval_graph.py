"""Part 3 approval graph tests: interrupts, branch isolation, revision, cap."""

from __future__ import annotations

from typing import Any

import pytest
from langgraph.checkpoint.memory import MemorySaver

from data.pipelines.rfp_approval.decisions import DecisionError
from data.pipelines.rfp_approval.flow import (
    ApprovalInputError,
    build_config,
    initial_state,
    pending_interrupts,
    resume_command,
    thread_id_for,
    validate_response_handoff,
)
from data.pipelines.rfp_approval.graph import build_graph

COMPLIANT_SELECCION = (
    "We will fill the 5 mid-management roles. We commit to a time-to-close of "
    "20 business days. All Nexova engagements include our standard 90-day "
    "satisfaction guarantee. Pricing is quoted in EUR."
)
COMPLIANT_CAPACITACION = (
    "The leadership program runs for 8 weeks and starts in 6 weeks. All Nexova "
    "engagements include our standard 90-day satisfaction guarantee. Pricing is "
    "quoted in EUR."
)
COMPLIANT_SOPORTE = (
    "We assign 12 agents across the 24/7 shifts and commit to a 24-hour "
    "response SLA for every support ticket. All Nexova engagements include our "
    "standard 90-day satisfaction guarantee. Pricing is quoted in USD."
)
NONCOMPLIANT_SOPORTE = "We assign 12 agents. Pricing is quoted in USD."


class ScriptedApprovalLLM:
    """Generator + relevance fake used only when a branch revises."""

    def __init__(self, drafts: list[str]) -> None:
        self.drafts = list(drafts)
        self.calls: list[str] = []

    def complete_json(self, **kwargs: Any) -> dict[str, Any]:
        purpose = str(kwargs.get("purpose") or "")
        self.calls.append(purpose)
        if purpose.startswith("rfp_response:"):
            draft = self.drafts.pop(0) if self.drafts else NONCOMPLIANT_SOPORTE
            return {"content_markdown": draft, "open_questions": []}
        if purpose.startswith("rfp_response_relevance:"):
            return {"pass": True, "missing_aspects": [], "notes": "ok"}
        raise AssertionError(f"Unexpected LLM purpose: {purpose}")


def _handoff(
    departments: list[dict[str, Any]],
    *,
    ticket_id: str = "11111111-1111-1111-1111-111111111111",
    hq: str = "spain",
    currency: str = "EUR",
    volume: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema": "rfp_response.handoff.v1",
        "ticket_id": ticket_id,
        "rfp_id": f"NXV-{ticket_id[:8]}",
        "client": {
            "client_name": "Vantex Retail Group" if hq == "spain" else "NubeSoft",
            "client_hq": hq,
            "currency": currency,
        },
        "metadata": {
            "client_name": "Vantex Retail Group" if hq == "spain" else "NubeSoft",
            "client_hq": hq,
            "currency": currency,
            "volume": volume or {"roles": 5, "participants": 40, "agents": 12},
        },
        "departments": departments,
        "currency": currency,
    }


def _seleccion(
    draft: str = COMPLIANT_SELECCION,
    *,
    ttc: float = 20,
) -> dict[str, Any]:
    return {
        "department_id": "seleccion",
        "owner": "Javier Almeida",
        "draft_content": draft,
        "evaluation_result": {
            "overall_pass": True,
            "compliance": {
                "commitments": {
                    "currency": "EUR",
                    "time_to_close_business_days": ttc,
                }
            },
        },
        "commitments": {"currency": "EUR", "time_to_close_business_days": ttc},
        "review_status": "passed",
        "key_aspects": {"summary": "executive search for mid-management roles"},
    }


def _capacitacion(draft: str = COMPLIANT_CAPACITACION) -> dict[str, Any]:
    return {
        "department_id": "capacitacion",
        "owner": "Elena Vargas",
        "draft_content": draft,
        "evaluation_result": {
            "overall_pass": True,
            "compliance": {"commitments": {"currency": "EUR", "training_weeks": 8}},
        },
        "commitments": {"currency": "EUR", "training_weeks": 8},
        "review_status": "passed",
        "key_aspects": {"summary": "leadership programme"},
    }


def _soporte(draft: str = COMPLIANT_SOPORTE, *, sla: int | None = 24) -> dict[str, Any]:
    return {
        "department_id": "soporte",
        "owner": "Roberto Díaz",
        "draft_content": draft,
        "evaluation_result": {
            "overall_pass": sla == 24,
            "compliance": {
                "commitments": {"currency": "USD", "response_sla_hours": sla}
            },
        },
        "commitments": {"currency": "USD", "response_sla_hours": sla},
        "review_status": "passed" if sla == 24 else "needs_human_review",
        "key_aspects": {"summary": "24/7 support with 12 agents"},
    }


def _start(
    handoff: dict[str, Any],
    *,
    llm: Any | None = None,
    checkpointer: Any,
    run_id: str = "run-1",
    max_iterations: int = 3,
):
    graph = build_graph(llm, checkpointer=checkpointer)
    config = build_config(thread_id_for(handoff["ticket_id"], run_id))
    state = graph.invoke(
        initial_state(handoff, max_iterations=max_iterations), config=config
    )
    return graph, config, state


def test_interrupts_per_department_and_approves_b_while_a_waits() -> None:
    checkpointer = MemorySaver()
    handoff = _handoff([_seleccion(), _capacitacion()])
    graph, config, state = _start(handoff, checkpointer=checkpointer)
    assert state["outcome"] == "prepared"
    pending = pending_interrupts(graph, config)
    assert len(pending) == 2
    by_department = {
        item["value"]["department_id"]: item for item in pending
    }
    assert set(by_department) == {"seleccion", "capacitacion"}
    seleccion_id = by_department["seleccion"]["id"]
    capacitacion_id = by_department["capacitacion"]["id"]

    state = graph.invoke(
        resume_command(
            capacitacion_id,
            {"action": "approve", "approver": "Elena Vargas"},
        ),
        config=config,
    )
    pending_after_b = pending_interrupts(graph, config)
    assert [item["value"]["department_id"] for item in pending_after_b] == [
        "seleccion"
    ]
    assert pending_after_b[0]["id"] == seleccion_id
    assert state["result"]["outcome"] == "approved"
    assert state["result"]["department_id"] == "capacitacion"

    state = graph.invoke(
        resume_command(seleccion_id, {"action": "approve", "approver": "Javier Almeida"}),
        config=config,
    )
    assert state["outcome"] == "completed"
    assert state["result"]["outcome"] == "completed"
    assert state["final_document"]["currency"] == "EUR"
    assert [section["department_id"] for section in state["final_document"]["sections"]] == [
        "seleccion",
        "capacitacion",
    ]
    assert pending_interrupts(graph, config) == []


def test_request_changes_reinterrupts_with_a_new_id_and_revises() -> None:
    checkpointer = MemorySaver()
    llm = ScriptedApprovalLLM([COMPLIANT_SOPORTE])
    handoff = _handoff(
        [_soporte(COMPLIANT_SOPORTE)],
        hq="miami",
        currency="USD",
        volume={"agents": 12},
    )
    graph, config, state = _start(handoff, llm=llm, checkpointer=checkpointer)
    pending = pending_interrupts(graph, config)
    assert len(pending) == 1
    first_id = pending[0]["id"]

    graph.invoke(
        resume_command(
            first_id,
            {
                "action": "request_changes",
                "feedback": "Make the SLA and the 90-day guarantee explicit.",
            },
        ),
        config=config,
    )
    second = pending_interrupts(graph, config)
    assert len(second) == 1
    assert second[0]["id"] != first_id
    assert second[0]["value"]["revision_round"] == 1
    assert llm.calls == ["rfp_response:soporte", "rfp_response_relevance:soporte"]

    state = graph.invoke(
        resume_command(
            second[0]["id"], {"action": "approve", "approver": "Roberto Díaz"}
        ),
        config=config,
    )
    assert state["outcome"] == "completed"
    assert "24-hour response SLA" in state["final_document"]["content_markdown"]


def test_arbitration_revises_before_the_first_human_interrupt() -> None:
    checkpointer = MemorySaver()
    llm = ScriptedApprovalLLM([COMPLIANT_SOPORTE])
    handoff = _handoff(
        [_soporte(NONCOMPLIANT_SOPORTE, sla=None)],
        hq="miami",
        currency="USD",
        volume={"agents": 12},
    )
    graph, config, state = _start(handoff, llm=llm, checkpointer=checkpointer)
    pending = pending_interrupts(graph, config)
    assert len(pending) == 1
    payload = pending[0]["value"]
    assert payload["revision_round"] == 1
    assert payload["arbitration"] == []
    assert "24-hour response SLA" in payload["draft_content"]
    assert [event["node"] for event in payload["trace"]].count("arbitrate") >= 2
    assert state["outcome"] == "prepared"


def test_iteration_cap_ends_needs_review_without_a_document() -> None:
    checkpointer = MemorySaver()
    llm = ScriptedApprovalLLM([NONCOMPLIANT_SOPORTE, NONCOMPLIANT_SOPORTE])
    handoff = _handoff(
        [_soporte(NONCOMPLIANT_SOPORTE, sla=None)],
        hq="miami",
        currency="USD",
        volume={"agents": 12},
    )
    graph, config, state = _start(
        handoff, llm=llm, checkpointer=checkpointer, max_iterations=1
    )
    assert pending_interrupts(graph, config) == []
    assert state["outcome"] == "needs_human_review"
    assert state["final_document"] is None
    result = state["result"]["departments"]["soporte"]
    assert result["approval_status"] == "needs_human_review"
    assert result["trigger_ids"] == ["support-sla-missing"]
    assert "Arbitration unresolved" in result["error"]


def test_stale_interrupt_id_is_rejected() -> None:
    checkpointer = MemorySaver()
    handoff = _handoff([_seleccion(), _capacitacion()])
    graph, config, _state = _start(handoff, checkpointer=checkpointer)
    pending = pending_interrupts(graph, config)
    first = pending[0]["id"]
    graph.invoke(
        resume_command(first, {"action": "approve", "approver": "Javier Almeida"}),
        config=config,
    )
    with pytest.raises(Exception):
        graph.invoke(
            resume_command(first, {"action": "approve", "approver": "Javier Almeida"}),
            config=config,
        )


def test_invalid_decision_is_rejected_by_the_graph() -> None:
    checkpointer = MemorySaver()
    handoff = _handoff([_seleccion()])
    graph, config, _state = _start(handoff, checkpointer=checkpointer)
    pending = pending_interrupts(graph, config)
    with pytest.raises(DecisionError):
        graph.invoke(
            resume_command(pending[0]["id"], {"action": "approve_with_changes"}),
            config=config,
        )


def test_thread_ids_isolate_concurrent_tickets() -> None:
    checkpointer = MemorySaver()
    first = _handoff(
        [_seleccion()],
        ticket_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    )
    second = _handoff(
        [_capacitacion()],
        ticket_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    )
    graph_one, config_one, _ = _start(first, checkpointer=checkpointer, run_id="run-a")
    graph_two, config_two, _ = _start(second, checkpointer=checkpointer, run_id="run-b")
    pending_one = pending_interrupts(graph_one, config_one)
    pending_two = pending_interrupts(graph_two, config_two)
    assert len(pending_one) == 1
    assert len(pending_two) == 1
    assert pending_one[0]["id"] != pending_two[0]["id"]
    graph_one.invoke(
        resume_command(
            pending_one[0]["id"], {"action": "approve", "approver": "Javier Almeida"}
        ),
        config=config_one,
    )
    assert pending_interrupts(graph_one, config_one) == []
    assert len(pending_interrupts(graph_two, config_two)) == 1


def test_trace_records_agent_input_output_and_timestamp() -> None:
    checkpointer = MemorySaver()
    handoff = _handoff([_seleccion()])
    graph, config, _state = _start(handoff, checkpointer=checkpointer)
    pending = pending_interrupts(graph, config)
    state = graph.invoke(
        resume_command(
            pending[0]["id"], {"action": "approve", "approver": "Javier Almeida"}
        ),
        config=config,
    )
    trace = state["trace"]
    assert {entry["node"] for entry in trace} >= {
        "prepare",
        "arbitrate",
        "await_approval",
        "record_approved",
        "finalize_document",
    }
    for entry in trace:
        assert entry["agent"]
        assert isinstance(entry["input"], dict)
        assert isinstance(entry["output"], dict)
        assert entry["timestamp"]


def test_empty_department_handoff_is_rejected() -> None:
    handoff = _handoff([])
    with pytest.raises(ApprovalInputError):
        validate_response_handoff(handoff)
