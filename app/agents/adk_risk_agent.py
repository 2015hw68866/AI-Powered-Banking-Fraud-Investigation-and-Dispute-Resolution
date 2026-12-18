"""Customer history and risk-indicator agents — triage, never verdicts."""

from typing import Any

from google.adk.agents.invocation_context import InvocationContext

from app.agents.adk_common import ServiceBackedAgent
from app.database.database import SessionLocal
from app.services import customer_history_service, risk_indicator_service


class CustomerHistoryAgent(ServiceBackedAgent):
    """Stage 4: dispute history; unavailable history is flagged."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        session = SessionLocal()
        try:
            evidence = customer_history_service.get_customer_history(
                session, state["case_id"]
            )
        finally:
            session.close()
        _, delta = self.audit(
            state,
            f"customer_history: {evidence.evidence_id} "
            f"({evidence.evidence_status})",
        )
        delta["customer_history"] = evidence.model_dump(mode="json")
        # Note: "customer_history" missing is already reported via
        # risk.missing_evidence — no separate append needed here.
        return delta


class RiskIndicatorAgent(ServiceBackedAgent):
    """Stage 5: aggregate indicators — never a fraud verdict."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        session = SessionLocal()
        try:
            risk = risk_indicator_service.analyze_risk_indicators(
                session, state["case_id"]
            )
        finally:
            session.close()
        _, delta = self.audit(
            state,
            f"risk_indicators: {len(risk.indicators)} indicator(s), "
            f"priority={risk.review_priority}",
        )
        delta["risk_indicators"] = risk.model_dump(mode="json")
        delta["missing_evidence"] = self.merged_list(
            state, "missing_evidence", list(risk.missing_evidence)
        )
        delta["contradictions"] = self.merged_list(
            state, "contradictions", list(risk.contradictions)
        )
        return delta


def build_customer_history_agent() -> CustomerHistoryAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return CustomerHistoryAgent(
        name="customer_history_agent",
        description=(
            "Retrieves customer dispute history; unavailable history is "
            "reported as missing evidence, never fabricated."
        ),
    )


def build_risk_indicator_agent() -> RiskIndicatorAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return RiskIndicatorAgent(
        name="risk_indicator_agent",
        description=(
            "Aggregates observed indicators, contradictions and missing "
            "evidence into a review priority — triage only, no verdict."
        ),
    )
