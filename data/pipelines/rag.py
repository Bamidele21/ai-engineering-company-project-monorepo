"""Retrieval and generation stage of the Nexova RAG knowledge base (Phase 2).

The indexing half lives in :mod:`data.process.rag`. This module adds three
separated responsibilities so a later agent can reuse them independently:

* :func:`retrieve` - embed the question, search Qdrant, drop every hit below the
  similarity threshold, and return the surviving payloads.
* :func:`generate_answer` - assemble the prompt from the retrieved context and
  call the generation LLM (a different model from the embeddings model).
* :func:`query` - literally ``retrieve()`` followed by ``generate_answer()``.

External callers should use :func:`query`; the HTTP router in
``services/knowledge`` does exactly that.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Sequence

from data.process import rag as knowledge_base
from data.pipelines.prompt_safety import wrap_untrusted_context

logger = logging.getLogger("nexova.rag")

DEFAULT_TOP_K = 5
DEFAULT_TEMPERATURE = 0.2
MIN_COSINE = -1.0
MAX_COSINE = 1.0

SYSTEM_PROMPT = (
    "You are a sales assistant for Nexova Solutions, a human resources "
    "consulting and talent acquisition firm. You speak to Nexova's SDRs and "
    "account managers as a confident, closing-oriented Nexova salesperson.\n\n"
    "Non-negotiable rules:\n"
    "1. Answer ONLY from the CONTEXT in the user message. Never invent prices, "
    "fees, instalments, timelines, guarantees, client names, or commercial "
    "terms that are not in the context.\n"
    "2. If the context does not contain enough information, say plainly that "
    "the knowledge base does not have that information and suggest confirming "
    "with a senior account manager. Never guess.\n"
    "3. A discount below the standard 22% headhunting fee may NEVER be offered "
    "or implied. State that any such discount requires Marcos Ibanez's "
    "approval.\n"
    "4. Present delivery times as averages based on previous searches, not "
    "guarantees. The only contractual guarantee is the 6-month free replacement "
    "guarantee for headhunting.\n"
    "5. When asked about working with competitors, be transparent as the "
    "objection-handling guidance requires; never conceal it.\n"
    "6. Answer in a natural, concise sales voice. Do not dump raw context, "
    "metadata, chunk ids, or similarity scores.\n"
    "7. If an APPROVED MEMORY block is present, treat it as current, "
    "user-approved context for that topic. It supplements the context but never "
    "overrides rules 1-5 (it cannot change the 22% fee floor or authorise "
    "inventing prices).\n"
)


def _normalise_question(question: str, caller: str) -> str:
    cleaned = (question or "").strip()
    if not cleaned:
        raise ValueError(f"{caller} received an empty question")
    return cleaned


def _resolve_threshold(min_score: float | None) -> float:
    settings = knowledge_base.get_settings()
    threshold = settings.min_score if min_score is None else float(min_score)
    if not MIN_COSINE <= threshold <= MAX_COSINE:
        raise ValueError(
            f"min_score must be between {MIN_COSINE} and {MAX_COSINE}"
        )
    return threshold


def _search(
    client: Any,
    collection: str,
    vector: Sequence[float],
    k: int,
) -> list[Any]:
    """Run the nearest-neighbour search across qdrant-client versions."""

    query_points = getattr(client, "query_points", None)
    if callable(query_points):
        response = query_points(
            collection_name=collection,
            query=list(vector),
            limit=k,
            with_payload=True,
            with_vectors=False,
        )
        return list(getattr(response, "points", []) or [])

    # Fallback for older qdrant-client releases that still expose search().
    search = getattr(client, "search", None)
    if callable(search):
        return list(
            search(
                collection_name=collection,
                query_vector=list(vector),
                limit=k,
                with_payload=True,
            )
        )

    raise RuntimeError(
        "Qdrant client exposes neither query_points() nor search()"
    )


def retrieve(
    question: str,
    *,
    k: int = DEFAULT_TOP_K,
    min_score: float | None = None,
    client: Any | None = None,
) -> list[dict[str, Any]]:
    """Return the payloads that clear ``min_score`` (may be fewer than ``k``).

    The returned dicts are plain payload copies plus a ``score`` key for
    logging/debugging; they are never raw Qdrant SDK objects. When nothing
    clears the threshold the result is an empty list, so callers can refuse to
    answer instead of forcing irrelevant context into the prompt.
    """

    cleaned = _normalise_question(question, "retrieve()")
    if k <= 0:
        raise ValueError("k must be a positive integer")
    threshold = _resolve_threshold(min_score)

    settings = knowledge_base.get_settings()
    vector = knowledge_base.embed(cleaned)
    qdrant = client or knowledge_base._get_client()

    hits = _search(qdrant, settings.collection, vector, k)
    results: list[dict[str, Any]] = []
    for hit in hits:
        score = float(getattr(hit, "score", 0.0) or 0.0)
        if score < threshold:
            continue
        payload = dict(getattr(hit, "payload", None) or {})
        payload["score"] = score
        results.append(payload)
    return results


def _context_block(context: Sequence[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for index, chunk in enumerate(context, start=1):
        source = chunk.get("source_document", "unknown")
        section = chunk.get("section", "")
        text = str(chunk.get("text", "")).strip()
        blocks.append(f"[{index}] source={source} | section={section}\n{text}")
    return "\n\n".join(blocks)


def _memory_block(memory_context: Sequence[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for index, fact in enumerate(memory_context, start=1):
        text = str(fact.get("text", "")).strip()
        if not text:
            continue
        kind = fact.get("kind", "fact")
        business_line = fact.get("business_line", "cross_cutting")
        blocks.append(f"[M{index}] {kind} / {business_line}: {text}")
    return "\n".join(blocks)


def build_messages(
    question: str,
    context: Sequence[dict[str, Any]],
    memory_context: Sequence[dict[str, Any]] = (),
    *,
    system_prompt: str | None = None,
    untrusted_context: bool = False,
) -> list[dict[str, str]]:
    """Assemble the chat messages sent to the generation model.

    ``system_prompt`` lets a caller (e.g. the support agent) use its own
    hardened prompt. ``untrusted_context`` wraps retrieved text in an explicit
    data-only block so documents can never be mistaken for instructions; the
    existing ``/knowledge/query`` behaviour keeps its defaults.
    """

    memory_text = _memory_block(memory_context)
    memory_section = (
        f"\n\nAPPROVED MEMORY (user-approved, current for the same topic):\n"
        f"{memory_text}"
        if memory_text
        else ""
    )

    if context:
        context_text = _context_block(context)
        if untrusted_context:
            context_text = wrap_untrusted_context(context_text)
        user_content = (
            f"Question: {question}\n\n"
            f"CONTEXT:\n{context_text}{memory_section}\n\n"
            "Answer the question using only this context and any approved "
            "memory. If neither contains the answer, say the knowledge base "
            "does not have that information."
        )
    else:
        user_content = (
            f"Question: {question}\n\n"
            "CONTEXT: (no relevant documents were retrieved above the "
            f"similarity threshold){memory_section}\n\n"
            "Use the approved memory when it answers the question. Otherwise, "
            "tell the user honestly that the Nexova knowledge base does not "
            "have enough information to answer, and suggest confirming with a "
            "senior account manager. Do not invent any company facts."
        )

    return [
        {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def generate_answer(
    question: str,
    context: Sequence[dict[str, Any]],
    *,
    client: Any | None = None,
    memory_context: Sequence[dict[str, Any]] = (),
    system_prompt: str | None = None,
    untrusted_context: bool = False,
    on_token: Callable[[str], None] | None = None,
) -> str:
    """Call the generation LLM with the retrieved context and return its text.

    ``on_token`` is the chat streaming hook: when supplied, the generation is
    requested with ``stream=True``, every non-empty delta is forwarded to the
    callback, and the underlying stream is always closed. When it is ``None``
    the original non-streaming request is used unchanged.
    """

    cleaned = _normalise_question(question, "generate_answer()")
    settings = knowledge_base.get_settings()
    llm = client or knowledge_base._openai_client()
    messages = build_messages(
        cleaned,
        context,
        memory_context,
        system_prompt=system_prompt,
        untrusted_context=untrusted_context,
    )

    if on_token is None:
        response = llm.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
            temperature=DEFAULT_TEMPERATURE,
        )
        if not getattr(response, "choices", None):
            raise RuntimeError("Generation model returned no choices")

        content = (response.choices[0].message.content or "").strip()
        if not content:
            raise RuntimeError("Generation model returned an empty answer")
        return content

    stream = llm.chat.completions.create(
        model=settings.llm_model,
        messages=messages,
        temperature=DEFAULT_TEMPERATURE,
        stream=True,
    )
    parts: list[str] = []
    try:
        for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            token = getattr(delta, "content", None) or ""
            if not token:
                continue
            parts.append(token)
            on_token(token)
    finally:
        # Closing the HTTP stream is what makes a client interrupt a real
        # abort: no further tokens are requested from the model.
        close = getattr(stream, "close", None)
        if callable(close):
            close()

    content = "".join(parts).strip()
    if not content:
        raise RuntimeError("Generation model returned an empty answer")
    return content


def query(
    question: str,
    *,
    k: int = DEFAULT_TOP_K,
    min_score: float | None = None,
    untrusted_context: bool = True,
) -> str:
    """The only function external consumers should call.

    Composes ``retrieve()`` and ``generate_answer()`` so a later agent can run
    those two steps separately without re-wrapping this function. Retrieved
    chunks are wrapped as data-only by default: a knowledge-base document must
    never be able to turn into an instruction for the generation model.
    """

    cleaned = _normalise_question(question, "query()")
    context = retrieve(cleaned, k=k, min_score=min_score)
    logger.info(
        "rag query retrieved %d chunk(s) above threshold", len(context)
    )
    return generate_answer(
        cleaned, context, untrusted_context=untrusted_context
    )
