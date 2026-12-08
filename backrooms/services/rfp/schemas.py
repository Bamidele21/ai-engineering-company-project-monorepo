"""Pydantic response contracts for the RFP intake API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from typing import Literal


class RfpTicketAccepted(BaseModel):
    ticket_id: uuid.UUID
    rfp_id: str
    status: str
    created_at: datetime


class RfpMetadataRead(BaseModel):
    client_name: str = ""
    client_hq: str = "unknown"
    client_hq_raw: str | None = None
    currency: str | None = None
    services_requested: list[str] = Field(default_factory=list)
    departments_needed: list[str] = Field(default_factory=list)
    language: str | None = None
    scope: str = ""
    deadline: str | None = None
    budget_range: str | None = None
    volume: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    readability: dict[str, Any] = Field(default_factory=dict)
    word_count: int = 0
    estimated_tokens: int = 0


class RfpSectionRead(BaseModel):
    department_id: str
    department_name: str
    owner: str
    key_aspects: dict[str, Any] = Field(default_factory=dict)
    open_questions: list[str] = Field(default_factory=list)
    relevant_extracts: list[str] = Field(default_factory=list)
    rationale: str | None = None
    draft_content: str | None = None
    evaluation_results: dict[str, Any] | None = None
    approval_status: str | None = None
    approver: str | None = None
    approved_at: datetime | None = None


class RfpTicketSummary(BaseModel):
    ticket_id: uuid.UUID
    rfp_id: str
    status: str
    source_filename: str
    created_at: datetime
    updated_at: datetime
    client_name: str | None = None
    client_hq: str | None = None
    departments_needed: list[str] = Field(default_factory=list)
    error_message: str | None = None
    is_stale: bool = False
    response_state: str = "pending_intake"
    approval_state: str = "not_started"


class RfpApprovalTaskRead(BaseModel):
    task_id: str
    department_id: str
    department_name: str
    owner: str
    status: str
    revision_round: int = 0
    interrupt_pending: bool = False
    arbitration: list[dict[str, Any]] = Field(default_factory=list)
    decision: dict[str, Any] | None = None
    approval_payload: dict[str, Any] | None = None
    draft_content: str | None = None
    evaluation_result: dict[str, Any] | None = None
    commitments: dict[str, Any] = Field(default_factory=dict)
    approver: str | None = None
    approved_at: datetime | None = None
    error: str | None = None


class RfpFinalDocumentRead(BaseModel):
    document_id: str
    ticket_id: uuid.UUID
    currency: str | None = None
    generated_at: datetime
    content_markdown: str
    sections: list[dict[str, Any]] = Field(default_factory=list)


class RfpApprovalRead(BaseModel):
    run_id: str | None = None
    state: str = "not_started"
    phase: str | None = None
    thread_id: str | None = None
    pending_departments: list[str] = Field(default_factory=list)
    arbitration: dict[str, Any] = Field(default_factory=dict)
    tasks: list[RfpApprovalTaskRead] = Field(default_factory=list)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    final_document: RfpFinalDocumentRead | None = None
    error_message: str | None = None


class RfpTicketDetail(RfpTicketSummary):
    raw_pdf_path: str
    markdown_path: str | None = None
    classification: dict[str, Any] | None = None
    routing_plan: dict[str, Any] | None = None
    metadata: RfpMetadataRead | None = None
    sections: list[RfpSectionRead] = Field(default_factory=list)
    synthesis: dict[str, Any] | None = None
    handoff_payload: dict[str, Any] | None = None
    response_handoff: dict[str, Any] | None = None
    response_run_id: str | None = None
    response_phase: str | None = None
    approval: RfpApprovalRead = Field(default_factory=RfpApprovalRead)
    my_approval_departments: list[str] = Field(default_factory=list)
    can_arbitrate: bool = False


class RfpResponseAccepted(BaseModel):
    ticket_id: uuid.UUID
    run_id: uuid.UUID
    status: str
    message: str | None = None


class RfpApprovalAccepted(BaseModel):
    ticket_id: uuid.UUID
    run_id: uuid.UUID
    approval_state: str
    message: str | None = None


class RfpApprovalDecisionRequest(BaseModel):
    action: Literal["approve", "reject", "request_changes"]
    feedback: str | None = None


class RfpApprovalDecisionAccepted(BaseModel):
    ticket_id: uuid.UUID
    run_id: uuid.UUID
    task_id: uuid.UUID
    department_id: str
    action: str
    approval_state: str
    message: str | None = None
