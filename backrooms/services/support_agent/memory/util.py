"""Shared helpers for the Nexova support agent's memory layer."""

from __future__ import annotations

import json
import re
from typing import Any

_TOKEN_RE = re.compile(r"[a-z0-9]+")

STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "into", "about",
        "are", "was", "were", "has", "have", "had", "not", "but", "you", "your",
        "our", "their", "they", "them", "will", "would", "should", "could",
        "can", "may", "might", "does", "did", "doing", "now", "how", "what",
        "when", "where", "who", "why", "which", "all", "any", "some", "than",
        "then", "there", "here", "its", "it's", "a", "an", "of", "to", "in",
        "on", "at", "by", "or", "if", "so", "do", "is", "be", "as", "we",
    }
)


def extract_json(text: str) -> dict[str, Any] | None:
    """Extract the first JSON object from a model reply, tolerating fences."""

    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```$", "", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        payload = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def as_bool(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def clean_str(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def tokens(text: str) -> list[str]:
    """Lower-case word tokens with stopwords removed."""

    return [
        token
        for token in _TOKEN_RE.findall((text or "").lower())
        if token not in STOPWORDS and len(token) > 2
    ]
