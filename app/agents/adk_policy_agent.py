"""Policy retrieval agent — versioned citations or explicit abstention."""

from typing import Any

from google.adk.agents.invocation_context import InvocationContext

from app.agents.adk_common import ServiceBackedAgent
from app.database.database import SessionLocal
from app.services import policy_rag


class PolicyRetrievalAgent(ServiceBackedAgent):
    """Stage 6: synthetic policy RAG with citation metadata."""

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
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
        _, delta = self.audit(
            state,
            f"policy_retrieval: {len(citations)} citation(s), "
            f"abstained={result.abstained}",
        )
        delta["policy_citations"] = citations
        if result.abstained:
            delta["missing_evidence"] = self.merged_list(
                state,
                "missing_evidence",
                [f"policy:{result.abstain_reason or 'none'}"],
            )
        return delta


def build_policy_retrieval_agent() -> PolicyRetrievalAgent:
    """Fresh instance — ADK agents can only have one parent."""
    return PolicyRetrievalAgent(
        name="policy_retrieval_agent",
        description=(
            "Retrieves versioned synthetic policy passages with "
            "document, section and chunk citations; abstains when none "
            "are relevant."
        ),
    )
