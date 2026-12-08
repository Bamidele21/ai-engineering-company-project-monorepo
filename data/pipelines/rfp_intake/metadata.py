"""Metadata extraction agent for accepted RFP documents."""

from __future__ import annotations

from typing import Any

from data.pipelines.rfp_intake.departments import normalize_hq, split_known
from data.pipelines.rfp_intake.json_utils import string_list
from data.pipelines.rfp_intake.prompts import metadata_messages
from data.pipelines.rfp_intake.settings import max_markdown_chars
from data.pipelines.rfp_intake.text_utils import normalize_markdown, truncate_text

_VOLUME_KEYS = ("roles", "agents", "training_participants", "shifts")
_ALLOWED_MISSING_FIELDS = {
    "client_name",
    "client_hq_raw",
    "services_requested",
    "scope",
    "deadline",
    "budget_range",
    "volume",
}


class MetadataError(ValueError):
    """The metadata response violates the contract."""


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _clean_volume(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    volume: dict[str, Any] = {}
    for key in _VOLUME_KEYS:
        raw = value.get(key)
        if raw is None or raw == "":
            continue
        if key != "shifts":
            if isinstance(raw, bool):
                continue
            try:
                volume[key] = int(raw)
            except (TypeError, ValueError):
                cleaned = str(raw).strip()
                if cleaned:
                    volume[key] = cleaned
        else:
            cleaned = str(raw).strip()
            if cleaned:
                volume[key] = cleaned
    return volume


def extract_metadata(
    markdown: str,
    classification: dict[str, Any],
    llm: Any,
    *,
    max_chars: int | None = None,
) -> dict[str, Any]:
    """Extract Briefing metadata and normalize HQ/currency deterministically."""

    text = normalize_markdown(markdown)
    if not text:
        raise MetadataError("Cannot extract metadata from an empty document")

    limit = max_chars or max_markdown_chars()
    bounded, _ = truncate_text(text, limit)
    system, user = metadata_messages(bounded, classification)
    data = llm.complete_json(
        purpose="metadata",
        system=system,
        user=user,
        temperature=0.0,
        max_tokens=1_600,
    )

    client_name = _clean_text(data.get("client_name"))
    client_hq_raw = _clean_text(data.get("client_hq_raw")) or None
    client_hq, currency = normalize_hq(client_hq_raw)
    services = string_list(data.get("services_requested"))
    scope = _clean_text(data.get("scope"))
    deadline = _clean_text(data.get("deadline")) or None
    budget_range = _clean_text(data.get("budget_range")) or None
    volume = _clean_volume(data.get("volume"))
    departments_hint, _unknown = split_known(string_list(data.get("departments_needed")))

    missing = [
        field
        for field in string_list(data.get("missing_fields"))
        if field in _ALLOWED_MISSING_FIELDS
    ]
    deterministic_missing = {
        "client_name": client_name,
        "client_hq_raw": client_hq_raw,
        "services_requested": services,
        "scope": scope,
        "deadline": deadline,
        "budget_range": budget_range,
        "volume": volume,
    }
    for field, present in deterministic_missing.items():
        if not present and field not in missing:
            missing.append(field)

    return {
        "client_name": client_name,
        "client_hq": client_hq,
        "client_hq_raw": client_hq_raw,
        "currency": currency,
        "services_requested": services,
        "departments_needed": departments_hint,
        "language": _clean_text(data.get("language")) or "unknown",
        "scope": scope,
        "deadline": deadline,
        "budget_range": budget_range,
        "volume": volume,
        "missing_fields": missing,
        "raw_extraction": data,
    }
