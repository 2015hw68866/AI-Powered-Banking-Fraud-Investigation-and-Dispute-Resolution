"""Complaint Intake Agent — wraps the existing GenAI analyzer."""

from typing import Any

from google.adk.agents.invocation_context import InvocationContext

from app.agents.adk_common import ServiceBackedAgent
from app.database.database import SessionLocal
from app.services import complaint_analyzer


class ComplaintIntakeAgent(ServiceBackedAgent):
    """Stage 1: structured complaint analysis; never invents facts."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        session = SessionLocal()
        try:
            analysis = complaint_analyzer.analyze_complaint(
                session, state["case_id"]
            )
        finally:
            session.close()
        event_id, delta = self.audit(
            state, f"complaint_intake: allegation={analysis.allegation_type}"
        )
        delta["complaint_analysis"] = analysis.model_dump(mode="json")
        return delta


def build_complaint_intake_agent() -> ComplaintIntakeAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return ComplaintIntakeAgent(
        name="complaint_intake_agent",
        description=(
            "Analyzes the stored complaint via the validated GenAI "
            "analyzer; extracts facts and unknown fields without "
            "inventing information."
        ),
    )
