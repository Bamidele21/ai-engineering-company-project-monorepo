"""Small pure text helpers shared by the RFP agents."""

from __future__ import annotations

import re

_WHITESPACE = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?\b")


def truncate_text(text: str, limit: int) -> tuple[str, bool]:
    """Return (possibly truncated text, was_truncated)."""

    cleaned = text or ""
    if limit <= 0 or len(cleaned) <= limit:
        return cleaned, False
    return cleaned[:limit], True


def normalize_markdown(text: str) -> str:
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _WHITESPACE.sub(" ", cleaned)
    cleaned = _BLANK_LINES.sub("\n\n", cleaned)
    return cleaned.strip()


def numbers_in(text: str) -> set[str]:
    """Standalone numeric tokens, normalized for traceability comparisons."""

    return {match.group(0) for match in _NUMBER.finditer(text or "")}


def word_count(text: str) -> int:
    return len((text or "").split())
