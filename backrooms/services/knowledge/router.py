"""HTTP endpoint for the Nexova RAG knowledge base.

The router deliberately contains no retrieval or generation logic: it calls
``data.pipelines.rag.query()`` and returns only the generated answer string.
Chunks, similarity scores and other retrieval internals never reach the client.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException

from data.pipelines.rag import query

from services.Supply_directory_API.auth.dependencies import get_current_user
from services.Supply_directory_API.models import AuthenticatedUser

from .models import KnowledgeQueryRequest, KnowledgeQueryResponse

logger = logging.getLogger("nexova.knowledge")

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/query", response_model=KnowledgeQueryResponse)
def answer_question(
    payload: KnowledgeQueryRequest,
    _current_user: AuthenticatedUser = Depends(get_current_user),
) -> KnowledgeQueryResponse:
    try:
        answer = query(payload.question)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001 - mapped to a safe 503
        logger.exception("knowledge query failed")
        raise HTTPException(
            status_code=503, detail="Knowledge base unavailable"
        ) from error

    return KnowledgeQueryResponse(answer=answer)
