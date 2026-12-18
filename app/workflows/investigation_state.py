"""Typed investigation state for the LangGraph workflow.

The graph mutates this TypedDict between nodes; system boundaries
(API in/out) revalidate with Pydantic schemas.
"""

import operator
from typing import Annotated, Any, TypedDict


class InvestigationState(TypedDict, total=False):
    """State carried between investigation workflow nodes.

    ``audit_event_ids`` uses an additive reducer so every node appends
    its audit events rather than overwriting the list.
    """

    case_id: str
    runtime: str
    actor_id: str

    complaint_analysis: dict[str, Any] | None
    transaction_evidence: dict[str, Any] | None
    device_evidence: dict[str, Any] | None
    customer_history: dict[str, Any] | None
    risk_indicators: dict[str, Any] | None
    policy_citations: list[dict[str, Any]]

    missing_evidence: list[str]
    contradictions: list[str]

    recommendation: str | None
    review_priority: str | None
    review_required: bool
    review_decision: dict[str, Any] | None

    report: dict[str, Any] | None
    workflow_status: str
    error_details: str | None

    audit_event_ids: Annotated[list[str], operator.add]
