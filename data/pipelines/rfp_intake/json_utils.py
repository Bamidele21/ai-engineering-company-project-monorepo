"""Tolerant JSON extraction for the RFP agents' strict-JSON prompts."""

from __future__ import annotations

import json
from typing import Any


class JsonExtractionError(ValueError):
    """Raised when a model response contains no parseable JSON object."""


def _strip_code_fences(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if len(lines) >= 2 and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _balanced_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def extract_json_object(raw: str) -> dict[str, Any]:
    """Parse the first balanced JSON object, ignoring fences and prose."""

    text = _strip_code_fences(raw or "")
    candidate = _balanced_object(text)
    if candidate is None:
        raise JsonExtractionError("Model response did not contain a JSON object")
    try:
        parsed = json.loads(candidate, strict=False)
    except json.JSONDecodeError as error:
        raise JsonExtractionError(f"Invalid JSON object: {error}") from error
    if not isinstance(parsed, dict):
        raise JsonExtractionError("Model response JSON was not an object")
    return parsed


def string_list(value: Any) -> list[str]:
    """Coerce a model field to a clean list of non-empty strings."""

    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result
