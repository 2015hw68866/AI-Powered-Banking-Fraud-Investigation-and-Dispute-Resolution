"""LangGraph multi-agent investigation workflow.

Eight-node StateGraph over :class:`InvestigationState`:

    complaint_intake -> transaction_evidence -> device_evidence
    -> customer_history -> risk_indicators -> policy_retrieval
    -> reporting -> human_review_gate (interrupt) -> END

Checkpointing uses ``SqliteSaver`` on a durable SQLite file
(``CHECKPOINT_DB``), so interrupted runs survive process restarts.
The human-review gate pauses via ``langgraph.types.interrupt`` — but
authorization is enforced at the FastAPI service layer, not by the
graph itself.
"""

import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from typing import Callable

from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.api.deps import record_audit_event
from app.database.database import SessionLocal
from app.models.schemas import (
    InvestigationReport,
    ReviewDecision,
    ReviewPriority,
)
from app.services import (
    complaint_analyzer,
    customer_history_service,
    device_service,
    policy_rag,
    risk_indicator_service,
    transaction_service,
)
from app.services.evidence_common import load_case_or_raise
from app.workflows.investigation_state import InvestigationState

load_dotenv()

CHECKPOINT_DB = "data/checkpoints.sqlite"
RUNTIME = "langgraph"
WORKFLOW_ACTOR = "langgraph-workflow"

_checkpointer: SqliteSaver | None = None


def get_checkpointer() -> SqliteSaver:
    """Return a process-wide durable SQLite checkpointer."""
    global _checkpointer
    if _checkpointer is None:
        path = os.getenv("CHECKPOINT_DB", CHECKPOINT_DB)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False)
        _checkpointer = SqliteSaver(conn)
        _checkpointer.setup()
    return _checkpointer


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _node(node_name: str) -> Callable:
    """Wrap a node: skip when failed, convert exceptions to a failed
    state instead of crashing the graph mid-investigation."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(state: InvestigationState) -> dict:
            if state.get("workflow_status") == "failed":
                return {}
            try:
                return fn(state)
            except GraphInterrupt:
                raise  # human-review pause must propagate to the executor
            except Exception as exc:  # noqa: BLE001 — fail safely
                return {
                    "workflow_status": "failed",
                    "error_details": f"{node_name}: {exc}",
                }

        return wrapper

    return decorator


def _audit(state: InvestigationState, event_type: str, description: str) -> str:
    """Record an audit event for the case; returns the event id."""
    session = SessionLocal()
    try:
        actor = state.get("actor_id") or WORKFLOW_ACTOR
        event = record_audit_event(
            session, state["case_id"], event_type, description, actor_id=actor
        )
        session.commit()
        return event.event_id
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


@_node("complaint_intake")
def complaint_intake(state: InvestigationState) -> dict:
    """Node 1: load the complaint and run GenAI analysis."""
    session = SessionLocal()
    try:
        analysis = complaint_analyzer.analyze_complaint(session, state["case_id"])
    finally:
        session.close()
    event_id = _audit(
        state, "investigation_node",
        f"complaint_intake: allegation={analysis.allegation_type}",
    )
    return {
        "complaint_analysis": analysis.model_dump(mode="json"),
        "audit_event_ids": [event_id],
    }


@_node("transaction_evidence")
def transaction_evidence(state: InvestigationState) -> dict:
    """Node 2: retrieve transaction evidence."""
    session = SessionLocal()
    try:
        evidence = transaction_service.get_transaction_evidence(
            session, state["case_id"]
        )
    finally:
        session.close()
    event_id = _audit(
        state, "investigation_node",
        f"transaction_evidence: {evidence.evidence_id} "
        f"({evidence.evidence_status})",
    )
    return {
        "transaction_evidence": evidence.model_dump(mode="json"),
        "audit_event_ids": [event_id],
    }


@_node("device_evidence")
def device_evidence(state: InvestigationState) -> dict:
    """Node 3: retrieve device and authentication evidence."""
    session = SessionLocal()
    try:
        evidence = device_service.get_device_evidence(
            session, state["case_id"]
        )
    finally:
        session.close()
    event_id = _audit(
        state, "investigation_node",
        f"device_evidence: {evidence.evidence_id} "
        f"({evidence.evidence_status})",
    )
    return {
        "device_evidence": evidence.model_dump(mode="json"),
        "audit_event_ids": [event_id],
    }


@_node("customer_history")
def customer_history(state: InvestigationState) -> dict:
    """Node 4: retrieve customer history (handles unavailable safely)."""
    session = SessionLocal()
    try:
        evidence = customer_history_service.get_customer_history(
            session, state["case_id"]
        )
    finally:
        session.close()
    updates: dict = {
        "customer_history": evidence.model_dump(mode="json"),
        "audit_event_ids": [
            _audit(
                state, "investigation_node",
                f"customer_history: {evidence.evidence_id} "
                f"({evidence.evidence_status})",
            )
        ],
    }
    # Note: "customer_history" missing is already reported via
    # risk.missing_evidence — no separate append needed here.
    return updates


@_node("risk_indicators")
def risk_indicators(state: InvestigationState) -> dict:
    """Node 5: aggregate risk indicators — never a fraud verdict."""
    session = SessionLocal()
    try:
        risk = risk_indicator_service.analyze_risk_indicators(
            session, state["case_id"]
        )
    finally:
        session.close()
    event_id = _audit(
        state, "investigation_node",
        f"risk_indicators: {len(risk.indicators)} indicator(s), "
        f"priority={risk.review_priority}",
    )
    return {
        "risk_indicators": risk.model_dump(mode="json"),
        "missing_evidence": risk.missing_evidence,
        "contradictions": risk.contradictions,
        "audit_event_ids": [event_id],
    }


@_node("policy_retrieval")
def policy_retrieval(state: InvestigationState) -> dict:
    """Node 6: retrieve relevant synthetic policy passages."""
    analysis = state.get("complaint_analysis") or {}
    query = (
        f"{analysis.get('allegation_type', 'fraud')} "
        f"{state.get('transaction_evidence', {}).get('data', {}).get('transaction_channel', '')} "
        "dispute investigation policy"
    )
    session = SessionLocal()
    try:
        result = policy_rag.retrieve_policy(
            session, state["case_id"], query
        )
    finally:
        session.close()

    citations = [p.model_dump(mode="json") for p in result.results]
    updates: dict = {
        "policy_citations": citations,
        "audit_event_ids": [
            _audit(
                state, "investigation_node",
                f"policy_retrieval: {len(citations)} citation(s), "
                f"abstained={result.abstained}",
            )
        ],
    }
    if result.abstained:
        updates["missing_evidence"] = [
            f"policy:{result.abstain_reason or 'none'}"
        ]
    return updates


@_node("reporting")
def reporting(state: InvestigationState) -> dict:
    """Node 7: produce the normalized investigation report."""
    analysis = state.get("complaint_analysis") or {}
    risk = state.get("risk_indicators") or {}
    citations = state.get("policy_citations") or []

    evidence_refs = [
        ev["evidence_id"]
        for ev in (
            state.get("transaction_evidence"),
            state.get("device_evidence"),
            state.get("customer_history"),
            state.get("risk_indicators"),
        )
        if ev
    ]
    priority = risk.get("review_priority") or ReviewPriority.medium
    route = {
        ReviewPriority.high: "senior_analyst_review",
        ReviewPriority.medium: "analyst_review",
        ReviewPriority.low: "standard_queue",
    }.get(priority, "analyst_review")

    report = InvestigationReport(
        case_id=state["case_id"],
        runtime=state.get("runtime", RUNTIME),
        allegation_type=analysis.get("allegation_type", "suspicious"),
        complaint_summary=analysis.get("complaint_summary", ""),
        evidence_references=evidence_refs,
        observed_indicators=[i["name"] for i in risk.get("indicators", [])],
        contradictions=state.get("contradictions", []),
        missing_evidence=state.get("missing_evidence", []),
        policy_citations=[c for c in citations],
        review_priority=priority,
        recommended_route=route,
        review_required=True,
        workflow_status="awaiting_human_review",
        generated_at=datetime.now(timezone.utc),
    )
    event_id = _audit(
        state, "investigation_node",
        f"reporting: priority={priority}, route={route}",
    )
    return {
        "report": report.model_dump(mode="json"),
        "recommendation": route,
        "review_priority": priority,
        "workflow_status": "awaiting_human_review",
        "audit_event_ids": [event_id],
    }


@_node("human_review_gate")
def human_review_gate(state: InvestigationState) -> dict:
    """Node 8: persist recommendation, set pending_human_review, and
    pause via interrupt until an authorized analyst decides.

    Escalations re-arm the gate; approving or requesting more evidence
    completes the workflow. Authorization itself is enforced upstream
    at the service layer — this node only applies the decision.
    """
    case_id = state["case_id"]

    # Arm the gate exactly once (idempotent across interrupt re-runs).
    session = SessionLocal()
    try:
        case = load_case_or_raise(session, case_id)
        armed_ids: list[str] = []
        if case.case_status != "pending_human_review":
            case.case_status = "pending_human_review"
            case.updated_at = datetime.now(timezone.utc)
            armed_ids.append(
                record_audit_event(
                    session,
                    case_id,
                    "review_gate_armed",
                    "Recommendation persisted; awaiting human review.",
                    actor_id=WORKFLOW_ACTOR,
                ).event_id
            )
            session.commit()
    finally:
        session.close()

    events: list[str] = list(armed_ids)

    while True:
        payload = interrupt(
            {
                "type": "human_review_required",
                "case_id": case_id,
                "recommendation": state.get("recommendation"),
                "review_priority": state.get("review_priority"),
            }
        )
        # Resumed with an analyst decision (validated upstream).
        decision = payload.get("decision")
        rationale = payload.get("rationale", "")
        analyst = payload.get("analyst", "unknown")

        session = SessionLocal()
        try:
            case = load_case_or_raise(session, case_id)
            if decision == ReviewDecision.escalate.value:
                events.append(
                    record_audit_event(
                        session,
                        case_id,
                        "review_decision",
                        f"Escalated by {analyst} to senior review — {rationale}",
                        actor_id=analyst,
                    ).event_id
                )
                session.commit()
                continue  # re-arm the gate for the next decision

            status_map = {
                ReviewDecision.approve_route.value: "closed",
                ReviewDecision.reject_route.value: "investigating",
                ReviewDecision.request_more_evidence.value: "investigating",
            }
            case.case_status = status_map.get(decision, case.case_status)
            case.updated_at = datetime.now(timezone.utc)
            events.append(
                record_audit_event(
                    session,
                    case_id,
                    "review_decision",
                    f"Decision '{decision}' by {analyst} — {rationale}",
                    actor_id=analyst,
                ).event_id
            )
            events.append(
                record_audit_event(
                    session,
                    case_id,
                    "status_changed",
                    f"Status changed to {case.case_status} after analyst decision.",
                    actor_id=analyst,
                ).event_id
            )
            session.commit()
            return {
                "review_decision": payload,
                "review_required": False,
                "workflow_status": "completed",
                "audit_event_ids": events,
            }
        finally:
            session.close()


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------


def build_graph(checkpointer=None):
    """Compile the investigation StateGraph."""
    builder = StateGraph(InvestigationState)

    builder.add_node("complaint_intake", complaint_intake)
    builder.add_node("transaction_evidence", transaction_evidence)
    builder.add_node("device_evidence", device_evidence)
    builder.add_node("customer_history", customer_history)
    builder.add_node("risk_indicators", risk_indicators)
    builder.add_node("policy_retrieval", policy_retrieval)
    builder.add_node("reporting", reporting)
    builder.add_node("human_review_gate", human_review_gate)

    builder.add_edge(START, "complaint_intake")
    builder.add_edge("complaint_intake", "transaction_evidence")
    builder.add_edge("transaction_evidence", "device_evidence")
    builder.add_edge("device_evidence", "customer_history")
    builder.add_edge("customer_history", "risk_indicators")
    builder.add_edge("risk_indicators", "policy_retrieval")
    builder.add_edge("policy_retrieval", "reporting")
    builder.add_edge("reporting", "human_review_gate")
    builder.add_edge("human_review_gate", END)

    return builder.compile(checkpointer=checkpointer)


def initial_state(case_id: str, runtime: str, actor_id: str) -> InvestigationState:
    """Build the initial validated state for a new investigation run."""
    return InvestigationState(
        case_id=case_id,
        runtime=runtime,
        actor_id=actor_id,
        complaint_analysis=None,
        transaction_evidence=None,
        device_evidence=None,
        customer_history=None,
        risk_indicators=None,
        policy_citations=[],
        missing_evidence=[],
        contradictions=[],
        recommendation=None,
        review_priority=None,
        review_required=False,
        review_decision=None,
        report=None,
        workflow_status="running",
        error_details=None,
        audit_event_ids=[],
    )
