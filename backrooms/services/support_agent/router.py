"""Thin HTTP endpoint for the compiled support-agent graph.

The router contains no retrieval, routing, or tool logic: it validates transport
input, authenticates the caller, invokes the graph through the tracing runner,
and maps outcomes to safe HTTP responses.

Sprint 2 adds the existing bearer authentication so live incident lookups are
only available to authenticated staff, matching the incident manager's own
authorization boundary.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from services.Supply_directory_API.auth.dependencies import get_current_user
from services.Supply_directory_API.models import AuthenticatedUser

from .graph import get_compiled_graph
from .guardrails import observability
from .models import AgentQueryRequest, AgentQueryResponse
from .state import OUTCOME_ERROR, OUTCOME_INVALID_INPUT
from .tracing import run_graph

logger = logging.getLogger("nexova.agent")

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post(
    "/query",
    response_model=AgentQueryResponse,
    response_model_exclude_none=True,
)
def answer_question(
    payload: AgentQueryRequest,
    _current_user: AuthenticatedUser = Depends(get_current_user),
) -> AgentQueryResponse:
    conversation_id = payload.conversation_id or str(uuid.uuid4())
    user_id = str(getattr(_current_user, "id", "") or "")
    try:
        result = run_graph(
            get_compiled_graph(),
            payload.question,
            conversation_id=conversation_id,
            user_id=user_id,
        )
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

    return AgentQueryResponse(
        answer=result.answer,
        run_id=result.run_id,
        conversation_id=conversation_id,
        memory_proposal=result.memory_proposal,
        memory_decision=result.memory_decision,
    )


@router.get("/guardrails/summary")
def guardrail_summary(
    _current_user: AuthenticatedUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Session summary of guardrail blocks, redirects, and sanitizations."""

    return observability.snapshot()
