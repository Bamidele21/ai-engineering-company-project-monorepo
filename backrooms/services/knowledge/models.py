"""Request/response contracts for the knowledge-base endpoint."""

from pydantic import BaseModel, Field, field_validator


class KnowledgeQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def _strip_and_require_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        return cleaned


class KnowledgeQueryResponse(BaseModel):
    answer: str
