"""Thin HTTP endpoint for the compiled support-agent graph.

The router contains no retrieval or generation logic: it validates transport
input, invokes the graph through the tracing runner, and maps outcomes to safe
HTTP responses.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from .graph import get_compiled_graph
from .models import AgentQueryRequest, AgentQueryResponse
from .state import OUTCOME_ERROR, OUTCOME_INVALID_INPUT
from .tracing import run_graph

logger = logging.getLogger("nexova.agent")

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post("/query", response_model=AgentQueryResponse)
def answer_question(payload: AgentQueryRequest) -> AgentQueryResponse:
    try:
        result = run_graph(get_compiled_graph(), payload.question)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001 - mapped to a safe 503
        logger.exception("support agent query failed")
        raise HTTPException(
            status_code=503, detail="Support agent unavailable"
        ) from error

    if result.outcome == OUTCOME_ERROR:
        raise HTTPException(
            status_code=503,
            detail=(
                "I couldn't complete that request right now. "
                "Please try again."
            ),
        )
    if result.outcome == OUTCOME_INVALID_INPUT:
        raise HTTPException(status_code=422, detail="question must not be blank")

    return AgentQueryResponse(answer=result.answer, run_id=result.run_id)
