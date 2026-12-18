"""Transaction and Device evidence agents — read-only evidence tools."""

from typing import Any

from google.adk.agents.invocation_context import InvocationContext

from app.agents.adk_common import ServiceBackedAgent
from app.database.database import SessionLocal
from app.services import device_service, transaction_service


class TransactionEvidenceAgent(ServiceBackedAgent):
    """Stage 2: transaction evidence; preserves evidence/source IDs."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        session = SessionLocal()
        try:
            evidence = transaction_service.get_transaction_evidence(
                session, state["case_id"]
            )
        finally:
            session.close()
        _, delta = self.audit(
            state,
            f"transaction_evidence: {evidence.evidence_id} "
            f"({evidence.evidence_status})",
        )
        delta["transaction_evidence"] = evidence.model_dump(mode="json")
        return delta


class DeviceEvidenceAgent(ServiceBackedAgent):
    """Stage 3: device + authentication evidence; preserves status."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        session = SessionLocal()
        try:
            evidence = device_service.get_device_evidence(
                session, state["case_id"]
            )
        finally:
            session.close()
        _, delta = self.audit(
            state,
            f"device_evidence: {evidence.evidence_id} "
            f"({evidence.evidence_status})",
        )
        delta["device_evidence"] = evidence.model_dump(mode="json")
        return delta


def build_transaction_evidence_agent() -> TransactionEvidenceAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return TransactionEvidenceAgent(
        name="transaction_evidence_agent",
        description=(
            "Retrieves transaction evidence via the existing read-only "
            "tool; preserves evidence IDs and missing-field markers."
        ),
    )


def build_device_evidence_agent() -> DeviceEvidenceAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return DeviceEvidenceAgent(
        name="device_evidence_agent",
        description=(
            "Retrieves device recognition and authentication evidence; "
            "an unrecognized device alone never implies fraud."
        ),
    )
