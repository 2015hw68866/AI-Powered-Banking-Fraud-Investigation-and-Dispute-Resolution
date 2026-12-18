"""Customer history evidence tool.

Retrieves prior dispute history and verified customer confirmations for
the case's customer. This educational system has no customer-history
data source, so history evidence is honestly reported as unavailable —
previous disputes are never fabricated.
"""

from sqlalchemy.orm import Session

from app.models.schemas import EvidenceResponse, EvidenceStatus
from app.services.evidence_common import (
    load_case_or_raise,
    make_evidence_id,
    utc_now,
)

TOOL_NAME = "customer_history"
TOOL_SLUG = "HIST"

EXPECTED_FIELDS = [
    "customer_id",
    "previous_disputes",
    "previous_dispute_count",
    "verified_confirmations",
    "historical_indicators",
]


def get_customer_history(db: Session, case_id: str) -> EvidenceResponse:
    """Retrieve customer dispute history for a case.

    Args:
        db: Database session.
        case_id: Public case identifier (e.g. BFS-FRD-1001).

    Returns:
        EvidenceResponse. Only ``customer_id`` is known; all history
        fields are listed in ``missing_fields`` and the status is
        ``unavailable`` because no history source exists.

    Raises:
        CaseNotFoundError: If the case does not exist.
    """
    case = load_case_or_raise(db, case_id)

    data = {"customer_id": case.customer_id}
    missing = [f for f in EXPECTED_FIELDS if f not in data]

    return EvidenceResponse(
        case_id=case.case_id,
        tool_name=TOOL_NAME,
        evidence_id=make_evidence_id(TOOL_SLUG, case.case_id),
        evidence_status=EvidenceStatus.unavailable,
        source_id=f"customer_history:{case.customer_id}",
        retrieved_at=utc_now(),
        data=data,
        missing_fields=missing,
    )
