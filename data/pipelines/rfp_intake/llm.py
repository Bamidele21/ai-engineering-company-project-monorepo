"""OpenAI-compatible JSON client for the RFP intake agents.

The 4Geeks gateway is a LiteLLM proxy using the OpenAI wire format. Tests inject
any object exposing ``complete_json``; production uses :func:`get_llm`.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from data.pipelines.rfp_intake.json_utils import JsonExtractionError, extract_json_object
from data.pipelines.rfp_intake.settings import (
    llm_api_key,
    llm_model,
    llm_timeout_seconds,
    openai_base_url,
)

logger = logging.getLogger("nexova.rfp.llm")

DEFAULT_MAX_TOKENS = 1_400
MAX_REPAIR_TOKENS = 4_000
REPAIR_INSTRUCTION = (
    "Your previous response could not be parsed as a single JSON object. "
    "Return ONLY one valid JSON object matching the requested schema. "
    "No prose, no code fences, no explanations."
)


class LLMOutputError(RuntimeError):
    """The model repeatedly returned unusable output."""


class JsonLLM(Protocol):
    def complete_json(
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        feedback: str | None = None,
    ) -> dict[str, Any]: ...


class LiteLLMClient:
    """Thin wrapper around the OpenAI SDK with one JSON-repair retry."""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _openai(self) -> Any:
        if self._client is not None:
            return self._client
        from openai import OpenAI

        api_key = llm_api_key()
        if not api_key:
            raise RuntimeError(
                "4GEEKS_API_KEY must be configured to run the RFP intake agents"
            )
        self._client = OpenAI(
            api_key=api_key,
            base_url=openai_base_url(),
            timeout=llm_timeout_seconds(),
            max_retries=1,
        )
        return self._client

    def _call(
        self,
        *,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
        extra_messages: list[dict[str, str]] | None = None,
    ) -> tuple[str, str | None]:
        messages = [{"role": "system", "content": system}]
        if extra_messages:
            messages.extend(extra_messages)
        messages.append({"role": "user", "content": user})
        response = self._openai().chat.completions.create(
            model=llm_model(),
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if not getattr(response, "choices", None):
            raise LLMOutputError("The model returned no choices")
        choice = response.choices[0]
        content = (choice.message.content or "").strip()
        finish_reason = getattr(choice, "finish_reason", None)
        return content, finish_reason

    def complete_json(
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        feedback: str | None = None,
    ) -> dict[str, Any]:
        effective_user = user if not feedback else f"{user}\n\nCORRECTION: {feedback}"
        raw, finish_reason = self._call(
            system=system,
            user=effective_user,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        try:
            if not raw:
                raise JsonExtractionError("The model returned an empty response")
            return extract_json_object(raw)
        except JsonExtractionError as error:
            logger.warning(
                "rfp LLM JSON repair purpose=%s finish=%s error=%s",
                purpose,
                finish_reason,
                error,
            )
            repair_tokens = min(
                max(max_tokens * 2, max_tokens + 600), MAX_REPAIR_TOKENS
            )
            repair_user = f"{effective_user}\n\n{REPAIR_INSTRUCTION}"
            raw, finish_reason = self._call(
                system=system,
                user=repair_user,
                temperature=temperature,
                max_tokens=repair_tokens,
            )
            try:
                return extract_json_object(raw)
            except JsonExtractionError as repair_error:
                raise LLMOutputError(
                    f"The model returned invalid JSON for {purpose} twice "
                    f"(last finish_reason={finish_reason})"
                ) from repair_error


def get_llm() -> JsonLLM:
    return LiteLLMClient()
