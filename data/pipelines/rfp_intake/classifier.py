"""RFP classifier agent: is this document a legitimate Nexova RFP?"""

from __future__ import annotations

from typing import Any

from data.pipelines.rfp_intake.departments import DEPARTMENT_IDS
from data.pipelines.rfp_intake.json_utils import string_list
from data.pipelines.rfp_intake.llm import DEFAULT_MAX_TOKENS
from data.pipelines.rfp_intake.prompts import classifier_messages
from data.pipelines.rfp_intake.settings import max_markdown_chars
from data.pipelines.rfp_intake.text_utils import normalize_markdown, truncate_text


class ClassificationError(ValueError):
    """The classifier returned a verdict that violates the contract."""


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "1"}:
            return True
        if lowered in {"false", "no", "0"}:
            return False
    raise ClassificationError("Classifier response has no boolean is_rfp field")


def classify_document(
    markdown: str,
    llm: Any,
    *,
    max_chars: int | None = None,
) -> dict[str, Any]:
    """Return a normalized classification verdict.

    A missing/invalid verdict raises; the runner marks the ticket ``failed``
    rather than silently discarding a possibly valid RFP.
    """

    text = normalize_markdown(markdown)
    if not text:
        raise ClassificationError("Cannot classify an empty document")

    limit = max_chars or max_markdown_chars()
    bounded, truncated = truncate_text(text, limit)
    system, user = classifier_messages(bounded)
    data = llm.complete_json(
        purpose="classification",
        system=system,
        user=user,
        temperature=0.0,
        max_tokens=min(DEFAULT_MAX_TOKENS, 800),
    )

    detected = [value.lower() for value in string_list(data.get("detected_services"))]
    detected = [value for value in detected if value in DEPARTMENT_IDS]
    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(1.0, max(0.0, confidence))

    return {
        "is_rfp": _as_bool(data.get("is_rfp")),
        "confidence": confidence,
        "reason": str(data.get("reason") or "").strip(),
        "document_type": str(data.get("document_type") or "other").strip() or "other",
        "detected_services": detected,
        "language": str(data.get("language") or "unknown").strip() or "unknown",
        "markdown_truncated": truncated,
    }
