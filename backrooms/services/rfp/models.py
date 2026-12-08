"""SQLModel tables for RFP intake (Supabase PostgreSQL in production).

JSON columns use JSONB on PostgreSQL and plain JSON on SQLite so the backend
test suite can run against an isolated in-memory database.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from services.rfp.status import ANALYZING


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json_type() -> JSON:
    return JSON().with_variant(JSONB(), "postgresql")


class RfpTicket(SQLModel, table=True):
    """One uploaded PDF and its lifecycle status."""

    __tablename__ = "rfp_tickets"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    rfp_id: str = Field(index=True, unique=True)
    status: str = Field(default=ANALYZING, index=True)
    source_filename: str
    raw_pdf_path: str
    markdown_path: str | None = Field(default=None)
    celery_task_id: str | None = Field(default=None)
    uploader_user_id: str | None = Field(default=None)
    classification: dict[str, Any] | None = Field(
        default=None, sa_column=Column(_json_type(), nullable=True)
    )
    routing_plan: dict[str, Any] | None = Field(
        default=None, sa_column=Column(_json_type(), nullable=True)
    )
    error_message: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    handoff_payload: dict[str, Any] | None = Field(
        default=None, sa_column=Column(_json_type(), nullable=True)
    )
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow)


class RfpMetadata(SQLModel, table=True):
    """Metadata and readability metrics extracted from one RFP."""

    __tablename__ = "rfp_metadata"

    ticket_id: uuid.UUID = Field(foreign_key="rfp_tickets.id", primary_key=True)
    client_name: str = Field(default="")
    client_hq: str = Field(default="unknown")
    client_hq_raw: str | None = Field(default=None)
    currency: str | None = Field(default=None)
    services_requested: list[str] = Field(
        default_factory=list, sa_column=Column(_json_type(), nullable=False)
    )
    departments_needed: list[str] = Field(
        default_factory=list, sa_column=Column(_json_type(), nullable=False)
    )
    language: str | None = Field(default=None)
    scope: str = Field(default="", sa_column=Column(Text, nullable=False))
    deadline: str | None = Field(default=None)
    budget_range: str | None = Field(default=None)
    volume: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(_json_type(), nullable=False)
    )
    missing_fields: list[str] = Field(
        default_factory=list, sa_column=Column(_json_type(), nullable=False)
    )
    readability: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(_json_type(), nullable=False)
    )
    word_count: int = Field(default=0)
    estimated_tokens: int = Field(default=0)
    raw_extraction: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(_json_type(), nullable=False)
    )
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class RfpDepartmentSection(SQLModel, table=True):
    """Per-department key aspects; later parts fill the reserved columns."""

    __tablename__ = "rfp_department_sections"
    __table_args__ = (
        UniqueConstraint(
            "ticket_id", "department_id", name="uq_rfp_section_ticket_department"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    ticket_id: uuid.UUID = Field(foreign_key="rfp_tickets.id", index=True)
    department_id: str = Field(index=True)
    owner_name: str = Field(default="")
    key_aspects: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(_json_type(), nullable=False)
    )
    open_questions: list[str] = Field(
        default_factory=list, sa_column=Column(_json_type(), nullable=False)
    )
    relevant_extracts: list[str] = Field(
        default_factory=list, sa_column=Column(_json_type(), nullable=False)
    )
    rationale: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    # Reserved for Milestone 9 Parts 2 and 3; never written in Part 1.
    draft_content: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    evaluation_results: dict[str, Any] | None = Field(
        default=None, sa_column=Column(_json_type(), nullable=True)
    )
    approval_status: str | None = Field(default=None)
    approver: str | None = Field(default=None)
    approved_at: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class RfpResponseRun(SQLModel, table=True):
    """One Part 2 generation/evaluation run for a ticket.

    Multiple runs are retained for audit and re-runs. ``state`` (queued,
    running, succeeded, needs_review, failed) is the authoritative signal for
    the API's ``response_state``; ticket status alone cannot distinguish a
    running ``under_evaluation`` from a finished one.
    """

    __tablename__ = "rfp_response_runs"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    ticket_id: uuid.UUID = Field(foreign_key="rfp_tickets.id", index=True)
    state: str = Field(default="queued", index=True)
    phase: str | None = Field(default=None)
    celery_task_id: str | None = Field(default=None)
    runner_attempts: int = Field(default=0)
    handoff_payload: dict[str, Any] | None = Field(
        default=None, sa_column=Column(_json_type(), nullable=True)
    )
    error_message: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    started_at: datetime | None = Field(default=None)
    finished_at: datetime | None = Field(default=None)
    updated_at: datetime = Field(default_factory=_utcnow)