"""ADK coordinator: deterministic SequentialAgent composition.

Evidence collection and reporting run in a fixed order — security-
critical steps are never delegated to unrestricted agent routing. Each
specialist reuses an existing read-only service; agents have no
refund, freeze, or fraud-verdict capabilities.
"""

from google.adk.agents import SequentialAgent

from app.agents.adk_complaint_agent import build_complaint_intake_agent
from app.agents.adk_evidence_agent import (
    build_device_evidence_agent,
    build_transaction_evidence_agent,
)
from app.agents.adk_policy_agent import build_policy_retrieval_agent
from app.agents.adk_reporting_agent import (
    build_human_review_gate_agent,
    build_reporting_agent,
)
from app.agents.adk_risk_agent import (
    build_customer_history_agent,
    build_risk_indicator_agent,
)


def build_coordinator() -> SequentialAgent:
    """Compose the investigation pipeline as a SequentialAgent.

    Order mirrors the LangGraph node chain so both runtimes produce
    equivalent normalized reports.
    """
    return SequentialAgent(
        name="adk_investigation_coordinator",
        description=(
            "Deterministically coordinates complaint analysis, evidence "
            "collection, risk triage, policy retrieval, reporting, and "
            "the human-review gate for a fraud investigation."
        ),
        sub_agents=[
            build_complaint_intake_agent(),
            build_transaction_evidence_agent(),
            build_device_evidence_agent(),
            build_customer_history_agent(),
            build_risk_indicator_agent(),
            build_policy_retrieval_agent(),
            build_reporting_agent(),
            build_human_review_gate_agent(),
        ],
    )
