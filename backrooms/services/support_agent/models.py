"""Request/response contracts for ``POST /agent/query``."""

from typing import Any

from pydantic import BaseModel, Field, field_validator


class AgentQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=128)

    @field_validator("question")
    @classmethod
    def _strip_and_require_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        return cleaned

    @field_validator("conversation_id")
    @classmethod
    def _normalise_conversation_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AgentQueryResponse(BaseModel):
    answer: str
    run_id: str
    conversation_id: str
    memory_proposal: dict[str, Any] | None = None
    memory_decision: dict[str, Any] | None = None
