"""Generator tests: department separation, feedback retries, contract failures."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_response.generators import (
    GENERATORS,
    generate_capacitacion,
    generate_seleccion,
    generate_soporte,
)
from data.pipelines.rfp_response.models import DraftError

METADATA = {
    "client_name": "Vantex Retail Group",
    "client_hq": "spain",
    "currency": "EUR",
    "services_requested": ["executive search", "corporate training"],
    "volume": {"roles": 5, "training_participants": 40},
}

SELECTION = {
    "department_id": "seleccion",
    "owner": "Javier Almeida",
    "key_aspects": {
        "summary": "Executive search for 5 mid-management roles.",
        "what_nexova_needs": ["Role profiles", "Time-to-close"],
        "volume_figures": {"roles": 5},
    },
    "open_questions": ["What seniority mix is required?"],
}

TRAINING = {
    "department_id": "capacitacion",
    "owner": "Elena Vargas",
    "key_aspects": {
        "summary": "Quarterly leadership programme for 40 participants.",
        "volume_figures": {"training_participants": 40},
    },
    "open_questions": [],
}

SUPPORT = {
    "department_id": "soporte",
    "owner": "Roberto Díaz",
    "key_aspects": {
        "summary": "24/7 support with 12 agents.",
        "volume_figures": {"agents": 12},
    },
    "open_questions": [],
}


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        return dict(self.responses.pop(0))


def _draft(name: str) -> dict:
    return {
        "content_markdown": (
            f"## {name}\n\nAll Nexova engagements include our standard 90-day "
            "satisfaction guarantee."
        ),
        "open_questions": ["Confirm the start date."],
    }


@pytest.mark.parametrize("department_id", ["seleccion", "capacitacion", "soporte"])
def test_each_department_has_its_own_generator_and_prompt(department_id):
    llm = FakeLLM([_draft(department_id)])
    department = {
        "seleccion": SELECTION,
        "capacitacion": TRAINING,
        "soporte": SUPPORT,
    }[department_id]

    result = GENERATORS[department_id](METADATA, department, llm=llm)

    assert result["content_markdown"].startswith(f"## {department_id}")
    assert result["open_questions"] == ["Confirm the start date."]
    call = llm.calls[0]
    assert call["purpose"] == f"rfp_response:{department_id}"
    assert department["owner"] in call["system"]
    assert "90-day satisfaction guarantee" in call["system"]
    assert "original.pdf" not in call["user"]
    assert "markdown_path" not in call["user"]


def test_generator_uses_handoff_metadata_not_a_pdf():
    llm = FakeLLM([_draft("seleccion")])
    generate_seleccion(METADATA, SELECTION, llm=llm)
    user = llm.calls[0]["user"]
    assert "Vantex Retail Group" in user
    assert '"roles": 5' in user
    assert "Executive search for 5 mid-management roles" in user


def test_retry_carries_previous_draft_and_feedback():
    llm = FakeLLM([_draft("seleccion")])
    generate_seleccion(
        METADATA,
        SELECTION,
        llm=llm,
        attempt=2,
        previous_draft="## Old draft",
        feedback="Add the time-to-close.",
    )
    user = llm.calls[0]["user"]
    assert "## Old draft" in user
    assert "Add the time-to-close." in user


def test_generator_repairs_a_missing_content_field_once():
    llm = FakeLLM([{"content_markdown": ""}, _draft("soporte")])
    result = generate_soporte(METADATA, SUPPORT, llm=llm)
    assert "90-day satisfaction guarantee" in result["content_markdown"]
    assert len(llm.calls) == 2
    assert llm.calls[1]["feedback"] is not None


def test_generator_fails_after_two_invalid_responses():
    llm = FakeLLM([{"content_markdown": ""}, {"content_markdown": ""}])
    with pytest.raises(DraftError):
        generate_capacitacion(METADATA, TRAINING, llm=llm)
