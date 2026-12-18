"""Pydantic schemas for API request and response payloads.

All data in this project is synthetic and used strictly for educational
purposes. No real customer information is stored or processed.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RootResponse(BaseModel):
    """Response model for the root endpoint."""

    application: str
    status: str


class HealthResponse(BaseModel):
    """Response model for the health check endpoint."""

    status: str


class AllegationType(StrEnum):
    """Supported fraud allegation categories."""

    unauthorized = "unauthorized"
    duplicate = "duplicate"
    suspicious = "suspicious"


class AuthenticationStatus(StrEnum):
    """Customer authentication outcomes recorded on the transaction."""

    confirmed = "confirmed"
    not_confirmed = "not_confirmed"
    unknown = "unknown"


class CaseStatus(StrEnum):
    """Lifecycle statuses a fraud case can hold."""

    submitted = "submitted"
    investigating = "investigating"
    pending_human_review = "pending_human_review"
    closed = "closed"


class FraudCaseCreate(BaseModel):
    """Payload for registering a new fraud complaint."""

    customer_id: str = Field(min_length=1)
    transaction_id: str = Field(min_length=1)
    complaint_text: str = Field(min_length=1)
    allegation_type: AllegationType
    transaction_amount: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    transaction_channel: str = Field(min_length=1)
    merchant: str | None = None
    customer_location: str = Field(min_length=1)
    transaction_location: str = Field(min_length=1)
    device_recognized: bool
    authentication_status: AuthenticationStatus
    case_id: str | None = Field(default=None, min_length=1)

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value: object) -> object:
        """Uppercase the currency code so 'inr' is accepted as 'INR'."""
        return value.upper() if isinstance(value, str) else value

    @field_validator(
        "customer_id",
        "transaction_id",
        "complaint_text",
        "transaction_channel",
        "customer_location",
        "transaction_location",
    )
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        """Reject whitespace-only strings and trim surrounding spaces."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class FraudCaseResponse(BaseModel):
    """Full representation of a fraud case."""

    model_config = ConfigDict(from_attributes=True)

    case_id: str
    customer_id: str
    transaction_id: str
    complaint_text: str
    allegation_type: AllegationType
    transaction_amount: float
    currency: str
    transaction_channel: str
    merchant: str | None
    customer_location: str
    transaction_location: str
    device_recognized: bool
    authentication_status: AuthenticationStatus
    case_status: CaseStatus
    created_at: datetime
    updated_at: datetime


class FraudCaseStatusResponse(BaseModel):
    """Investigation status of a fraud case."""

    case_id: str
    case_status: CaseStatus
    updated_at: datetime


class CaseStatusUpdate(BaseModel):
    """Payload for an authorized case status transition."""

    new_status: CaseStatus
    reason: str | None = None


class AuditEventResponse(BaseModel):
    """A single append-only audit event."""

    model_config = ConfigDict(from_attributes=True)

    event_id: str
    case_id: str
    event_type: str
    event_description: str
    actor_id: str
    timestamp: datetime


class EvidenceStatus(StrEnum):
    """Availability of a piece of retrieved evidence."""

    available = "available"
    partial = "partial"
    unavailable = "unavailable"


class EvidenceResponse(BaseModel):
    """Shared envelope returned by every evidence tool.

    ``data`` holds only fields that were actually retrieved — missing
    fields are never invented and are listed in ``missing_fields``.
    """

    case_id: str
    tool_name: str
    evidence_id: str
    evidence_status: EvidenceStatus
    source_id: str
    retrieved_at: datetime
    data: dict
    missing_fields: list[str]


class ReviewPriority(StrEnum):
    """Suggested analyst review priority. NOT a fraud verdict."""

    low = "low"
    medium = "medium"
    high = "high"


class RiskIndicator(BaseModel):
    """A single observed risk indicator and its supporting evidence."""

    name: str
    description: str
    evidence_ids: list[str]


class RiskAnalysisResponse(EvidenceResponse):
    """Evidence envelope plus the aggregated risk indicator analysis."""

    indicators: list[RiskIndicator]
    contradictions: list[str]
    missing_evidence: list[str]
    review_priority: ReviewPriority


class ComplaintAnalysis(BaseModel):
    """Validated structured output of the GenAI complaint analyzer.

    ``case_id``, ``model_name``, ``analyzed_at`` and
    ``source_references`` are set server-side — they are never taken
    from model output.
    """

    case_id: str
    allegation_type: AllegationType
    complaint_summary: str = Field(min_length=1)
    extracted_facts: dict[str, str | int | float | bool | None]
    unknown_fields: list[str]
    validation_flags: list[str]
    source_references: list[str]
    model_name: str
    analyzed_at: datetime


class PolicySearchRequest(BaseModel):
    """Request body for the policy search endpoint."""

    query: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=10)


class PolicyPassage(BaseModel):
    """A retrieved policy passage with full citation metadata."""

    document_id: str
    document_title: str
    version: str
    section_id: str
    chunk_id: str
    source_reference: str
    retrieval_score: float
    policy_text: str


class PolicySearchResponse(BaseModel):
    """Policy retrieval result; explicit abstention when nothing is
    sufficiently relevant."""

    case_id: str
    query: str
    results: list[PolicyPassage]
    abstained: bool
    abstain_reason: str | None
    warnings: list[str]
    retrieved_at: datetime


class InvestigationStartRequest(BaseModel):
    """Request body for starting an investigation."""

    runtime: Literal["langgraph", "google_adk"] = "langgraph"


class InvestigationStatusResponse(BaseModel):
    """Status of an investigation run."""

    case_id: str
    runtime: str
    workflow_status: str
    review_required: bool
    review_priority: str | None
    error_details: str | None
    audit_event_ids: list[str]
    created_at: datetime
    updated_at: datetime


class InvestigationReport(BaseModel):
    """Normalized investigation report — reusable across runtimes
    (LangGraph now, Google ADK later). Advisory only: contains no
    executable actions and no fraud verdict."""

    case_id: str
    runtime: str
    allegation_type: str
    complaint_summary: str
    evidence_references: list[str]
    observed_indicators: list[str]
    contradictions: list[str]
    missing_evidence: list[str]
    policy_citations: list[PolicyPassage]
    review_priority: ReviewPriority
    recommended_route: str
    review_required: bool
    workflow_status: str
    generated_at: datetime


class ReviewQueueItem(BaseModel):
    """One row of the analyst human-review queue."""

    case_id: str
    customer_id: str
    allegation_type: str
    transaction_amount: float | None
    currency: str | None
    case_status: str
    runtime: str
    review_priority: str | None
    recommended_route: str | None


class ReviewDecision(StrEnum):
    """Analyst routing decisions — investigation routing only, never
    refunds, freezes or fraud verdicts."""

    approve_route = "approve_route"
    reject_route = "reject_route"
    request_more_evidence = "request_more_evidence"
    escalate = "escalate"


class ReviewDecisionRequest(BaseModel):
    """Analyst disposition for a case at the human-review gate."""

    decision: ReviewDecision
    rationale: str = Field(min_length=10)

    @field_validator("rationale")
    @classmethod
    def _rationale_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 10:
            raise ValueError("rationale must be at least 10 characters")
        return stripped
