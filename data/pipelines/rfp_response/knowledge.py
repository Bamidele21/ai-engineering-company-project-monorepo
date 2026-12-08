"""Optional knowledge-base grounding for proposal generators.

Qdrant is a best-effort enhancement: a disabled, empty, or failing retrieval
must never fail a ticket. The import is lazy so the repository-root test
environment does not need ``qdrant-client``.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from data.pipelines.rfp_intake.departments import department_name
from data.pipelines.rfp_response import settings

logger = logging.getLogger("nexova.rfp.response.knowledge")

RetrieveFn = Callable[..., list[dict[str, Any]]]


def _query(department_id: str, metadata: dict[str, Any]) -> str:
    services = ", ".join(str(value) for value in metadata.get("services_requested") or [])
    scope = str(metadata.get("scope") or "")[:300]
    return " ".join(
        part
        for part in (
            department_name(department_id),
            services,
            scope,
            "Nexova pricing policy delivery terms",
        )
        if part
    )


def _resolve_retrieve_fn(retrieve_fn: RetrieveFn | None) -> RetrieveFn | None:
    if retrieve_fn is not None:
        return retrieve_fn
    try:
        from data.pipelines.rag import retrieve as rag_retrieve
    except Exception:  # noqa: BLE001 - optional dependency
        logger.warning("RFP response KB unavailable: rag module could not be imported")
        return None
    return rag_retrieve


def retrieve_references(
    department_id: str,
    metadata: dict[str, Any],
    *,
    retrieve_fn: RetrieveFn | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (snippets, sources) for one department; never raises."""

    if not settings.kb_enabled():
        return [], []

    function = _resolve_retrieve_fn(retrieve_fn)
    if function is None:
        return [], []

    try:
        hits = function(
            _query(department_id, metadata),
            k=settings.kb_top_k(),
            min_score=settings.kb_min_score(),
        )
    except Exception as error:  # noqa: BLE001 - KB is optional
        logger.warning(
            "RFP response KB retrieval failed department=%s error=%s",
            department_id,
            error,
        )
        return [], []

    snippets: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    for hit in hits or []:
        if not isinstance(hit, dict):
            continue
        text = str(hit.get("text") or "").strip()
        if not text:
            continue
        source = {
            "source_document": hit.get("source_document"),
            "section": hit.get("section"),
            "score": hit.get("score"),
        }
        snippets.append({**source, "text": text})
        sources.append(source)
    return snippets, sources


__all__ = ["retrieve_references"]
