"""Unit tests for the per-department worker agent (happy/edge/failure)."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_intake.workers import (
    InventedFigureError,
    WorkerOutputError,
    run_department_worker,
)

SELECTION_TASK = {
    "department_id": "seleccion",
    "owner": "Javier Almeida",
    "focus": "Executive search for five mid-management roles",
    "extracts": [
        "Búsqueda ejecutiva para 5 posiciones de mandos medios (Retail Operations Manager, Regional Sales Manager).",
        "Primer informe de shortlist esperado en un plazo de 3 semanas desde la firma del contrato.",
    ],
}
METADATA = {
    "client_name": "Vantex Retail Group",
    "services_requested": ["executive search"],
    "volume": {"roles": 5},
    "deadline": "3 weeks",
}


class SequenceLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        return dict(self.responses.pop(0))


def test_worker_captures_volume_and_verbatim_quotes():
    llm = SequenceLLM(
        [
            {
                "summary": "Executive search for 5 mid-management roles.",
                "what_nexova_needs": ["Role profiles", "Time-to-close estimate"],
                "volume_figures": {"roles": 5},
                "estimated_effort": "3 weeks to shortlist",
                "open_questions": ["What seniority mix across the 5 roles?"],
                "source_quotes": [
                    "Búsqueda ejecutiva para 5 posiciones de mandos medios",
                    "Not actually in the document",
                ],
            }
        ]
    )
    section = run_department_worker(SELECTION_TASK, METADATA, llm)
    assert section["department_id"] == "seleccion"
    assert section["key_aspects"]["volume_figures"] == {"roles": 5}
    assert section["key_aspects"]["source_quotes"] == [
        "Búsqueda ejecutiva para 5 posiciones de mandos medios"
    ]
    assert section["relevant_extracts"] == SELECTION_TASK["extracts"]
    assert len(llm.calls) == 1


def test_worker_records_missing_volume_as_open_question():
    llm = SequenceLLM(
        [
            {
                "summary": "Selection support requested but the role count is not stated.",
                "what_nexova_needs": ["Number of roles", "Seniority"],
                "volume_figures": {},
                "estimated_effort": None,
                "open_questions": ["How many roles must Nexova fill?"],
                "source_quotes": [],
            }
        ]
    )
    task = {**SELECTION_TASK, "extracts": ["We need help hiring for our new team."]}
    section = run_department_worker(task, {"volume": {}}, llm)
    assert section["key_aspects"]["volume_figures"] == {}
    assert section["open_questions"] == ["How many roles must Nexova fill?"]


def test_invented_figure_triggers_one_correction_retry():
    llm = SequenceLLM(
        [
            {
                "summary": "Executive search for 99 roles.",
                "what_nexova_needs": ["Role profiles"],
                "volume_figures": {"roles": 99},
                "estimated_effort": None,
                "open_questions": [],
                "source_quotes": [],
            },
            {
                "summary": "Executive search for 5 mid-management roles.",
                "what_nexova_needs": ["Role profiles"],
                "volume_figures": {"roles": 5},
                "estimated_effort": None,
                "open_questions": [],
                "source_quotes": [],
            },
        ]
    )
    section = run_department_worker(SELECTION_TASK, METADATA, llm)
    assert section["key_aspects"]["volume_figures"] == {"roles": 5}
    assert len(llm.calls) == 2
    assert "99" in llm.calls[1]["feedback"]


def test_worker_fails_when_invented_figure_persists():
    invented = {
        "summary": "Executive search for 99 roles.",
        "what_nexova_needs": ["Role profiles"],
        "volume_figures": {"roles": 99},
        "estimated_effort": None,
        "open_questions": [],
        "source_quotes": [],
    }
    with pytest.raises(InventedFigureError):
        run_department_worker(SELECTION_TASK, METADATA, SequenceLLM([invented, invented]))


def test_malformed_worker_output_raises():
    with pytest.raises(WorkerOutputError):
        run_department_worker(
            SELECTION_TASK, METADATA, SequenceLLM([{"what_nexova_needs": []}])
        )


def test_unknown_department_raises():
    with pytest.raises(WorkerOutputError):
        run_department_worker(
            {**SELECTION_TASK, "department_id": "legal"}, METADATA, SequenceLLM([])
        )
