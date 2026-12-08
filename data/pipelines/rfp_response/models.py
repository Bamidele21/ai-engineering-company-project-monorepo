"""Small typed helpers for drafts and evaluation results.

The models are plain dicts/TypedDicts so the root test environment does not need
Pydantic or LangGraph.
"""

from __future__ import annotations

import hashlib
from typing import Any, TypedDict

from data.pipelines.rfp_intake.json_utils import string_list


class DraftError(ValueError):
    """The generator returned a draft that violates the section contract."""


class SectionDraft(TypedDict):
    content_markdown: str
    open_questions: list[str]


def normalize_draft(data: Any) -> SectionDraft:
    if not isinstance(data, dict):
        raise DraftError("The generator response was not a JSON object")
    content = str(data.get("content_markdown") or "").strip()
    if not content:
        raise DraftError("The generator response has no content_markdown")
    return {
        "content_markdown": content,
        "open_questions": string_list(data.get("open_questions")),
    }


def draft_sha256(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def normalize_evaluation(data: Any) -> dict[str, Any]:
    """Defensively normalize an evaluator component into the accepted shape."""

    if not isinstance(data, dict):
        return {}
    return dict(data)


__all__ = [
    "DraftError",
    "SectionDraft",
    "draft_sha256",
    "normalize_draft",
    "normalize_evaluation",
]
