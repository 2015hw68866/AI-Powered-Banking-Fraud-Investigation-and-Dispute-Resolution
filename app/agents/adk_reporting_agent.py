"""Reporting and human-review-gate agents.

The reporting agent emits the *same* normalized ``InvestigationReport``
schema as the LangGraph runtime. The gate agent persists the
recommendation and arms the case for human review — the actual pause/
resume is enforced by the FastAPI service layer (Step 5), which both
runtimes share.
"""

from datetime import datetime, timezone
from typing import Any

from google.adk.agents.invocation_context import InvocationContext

from app.agents.adk_common import WORKFLOW_ACTOR, ServiceBackedAgent
from app.api.deps import record_audit_event
from app.database.database import SessionLocal
from app.models.schemas import InvestigationReport, ReviewPriority
from app.services.evidence_common import load_case_or_raise


class ReportingAgent(ServiceBackedAgent):
    """Stage 7: normalized report + review route recommendation."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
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
        priority = risk.get("review_priority") or ReviewPriority.medium.value
        route = {
            ReviewPriority.high.value: "senior_analyst_review",
            ReviewPriority.medium.value: "analyst_review",
            ReviewPriority.low.value: "standard_queue",
        }.get(priority, "analyst_review")

        report = InvestigationReport(
            case_id=state["case_id"],
            runtime=state.get("runtime", "google_adk"),
            allegation_type=analysis.get("allegation_type", "suspicious"),
            complaint_summary=analysis.get("complaint_summary", ""),
            evidence_references=evidence_refs,
            observed_indicators=[
                i["name"] for i in risk.get("indicators", [])
            ],
            contradictions=state.get("contradictions", []),
            missing_evidence=state.get("missing_evidence", []),
            policy_citations=citations,
            review_priority=priority,
            recommended_route=route,
            review_required=True,
            workflow_status="awaiting_human_review",
            generated_at=datetime.now(timezone.utc),
        )
        _, delta = self.audit(
            state, f"reporting: priority={priority}, route={route}"
        )
        delta.update(
            {
                "report": report.model_dump(mode="json"),
                "recommendation": route,
                "review_priority": priority,
                "review_required": True,
                "workflow_status": "awaiting_human_review",
            }
        )
        return delta


class HumanReviewGateAgent(ServiceBackedAgent):
    """Stage 8: persist the recommendation and arm the review gate.

    Sets the case to ``pending_human_review`` and audits it. It does NOT
    decide outcomes — analyst dispositions are applied by the shared
    service-layer review endpoint for both runtimes.
    """

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        session = SessionLocal()
        try:
            case = load_case_or_raise(session, state["case_id"])
            event_ids: list[str] = []
            if case.case_status != "pending_human_review":
                case.case_status = "pending_human_review"
                case.updated_at = datetime.now(timezone.utc)
                event_ids.append(
                    record_audit_event(
                        session,
                        state["case_id"],
                        "review_gate_armed",
                        "Recommendation persisted; awaiting human review.",
                        actor_id=WORKFLOW_ACTOR,
                    ).event_id
                )
                session.commit()
        finally:
            session.close()

        _, delta = self.audit(
            state, "human_review_gate: gate armed, awaiting analyst"
        )
        delta["audit_event_ids"] = self.merged_list(
            state, "audit_event_ids", event_ids + [delta["audit_event_ids"][-1]]
        )
        delta["workflow_status"] = "pending_human_review"
        delta["review_required"] = True
        return delta


def build_reporting_agent() -> ReportingAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return ReportingAgent(
        name="reporting_agent",
        description=(
            "Builds the normalized investigation report with "
            "evidence-backed findings, review priority and recommended "
            "analyst route."
        ),
    )


def build_human_review_gate_agent() -> HumanReviewGateAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return HumanReviewGateAgent(
        name="human_review_gate_agent",
        description=(
            "Persists the recommendation and marks the case "
            "pending_human_review. Never decides outcomes — "
            "dispositions come only from the authorized analyst "
            "review endpoint."
        ),
    )
