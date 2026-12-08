"""Deterministic selection of department-relevant, verbatim RFP extracts."""

from __future__ import annotations

from typing import Iterable

from data.pipelines.rfp_intake.departments import (
    DEPARTMENT_CATALOG,
    department_keywords,
)
from data.pipelines.rfp_intake.settings import department_extract_chars
from data.pipelines.rfp_intake.text_utils import normalize_markdown


def split_paragraphs(markdown: str) -> list[str]:
    """Split on blank lines, falling back to lines for one-paragraph PDFs."""

    text = normalize_markdown(markdown)
    if not text:
        return []
    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    if len(paragraphs) <= 1:
        paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    return [part for part in paragraphs if len(part) >= 20]


def keyword_hits(markdown: str, department_id: str) -> int:
    lowered = (markdown or "").lower()
    return sum(lowered.count(keyword) for keyword in department_keywords(department_id))


def select_department_extracts(
    markdown: str,
    department_ids: Iterable[str],
    *,
    max_chars: int | None = None,
) -> dict[str, list[str]]:
    """Return verbatim paragraphs per department, bounded by a character budget."""

    budget = max_chars or department_extract_chars()
    paragraphs = split_paragraphs(markdown)
    if not paragraphs:
        return {department_id: [] for department_id in department_ids}

    selected: dict[str, list[str]] = {}
    for department_id in department_ids:
        entry = DEPARTMENT_CATALOG.get(department_id)
        if entry is None:
            selected[department_id] = []
            continue
        keywords = tuple(entry["keywords"])
        scored = []
        for index, paragraph in enumerate(paragraphs):
            lowered = paragraph.lower()
            score = sum(lowered.count(keyword) for keyword in keywords)
            if score:
                scored.append((score, index, paragraph))
        scored.sort(key=lambda item: (-item[0], item[1]))

        chosen: list[str] = []
        used = 0
        for _score, _index, paragraph in scored:
            if used + len(paragraph) > budget and chosen:
                break
            chosen.append(paragraph)
            used += len(paragraph)
        if not chosen:
            # No keyword match: give the worker bounded context instead of nothing.
            fallback = []
            fallback_used = 0
            for paragraph in paragraphs:
                if fallback_used + len(paragraph) > min(budget, 2_000) and fallback:
                    break
                fallback.append(paragraph)
                fallback_used += len(paragraph)
            chosen = fallback
        selected[department_id] = chosen
    return selected


def filter_unsupported_departments(
    markdown: str, department_ids: Iterable[str]
) -> tuple[list[str], list[str]]:
    """Split departments into (has keyword evidence, no evidence)."""

    kept: list[str] = []
    dropped: list[str] = []
    for department_id in department_ids:
        if keyword_hits(markdown, department_id) > 0:
            kept.append(department_id)
        else:
            dropped.append(department_id)
    return kept, dropped
