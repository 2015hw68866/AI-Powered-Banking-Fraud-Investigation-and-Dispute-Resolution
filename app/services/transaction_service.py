"""Transaction evidence tool.

Retrieves the transaction facts recorded on the fraud case. Fields that
are not stored in this system (e.g. the acquirer-side transaction
timestamp and final transaction status) are reported as missing — they
are never invented.
"""

from sqlalchemy.orm import Session

from app.models.schemas import EvidenceResponse
from app.services.evidence_common import (
    load_case_or_raise,
    make_evidence_id,
    status_for,
    utc_now,
)

TOOL_NAME = "transaction_evidence"
TOOL_SLUG = "TXN"

# Fields this tool is expected to retrieve for a complete picture.
EXPECTED_FIELDS = [
    "transaction_id",
    "customer_id",
    "transaction_amount",
    "currency",
    "transaction_channel",
    "merchant",
    "transaction_location",
    "transaction_timestamp",
    "transaction_status",
]


def get_transaction_evidence(db: Session, case_id: str) -> EvidenceResponse:
    """Retrieve transaction evidence for a case.

    Args:
        db: Database session.
        case_id: Public case identifier (e.g. BFS-FRD-1001).

    Returns:
        EvidenceResponse populated with the fields actually present on
        the case record. Absent fields are listed in ``missing_fields``.

    Raises:
        CaseNotFoundError: If the case does not exist.
    """
    case = load_case_or_raise(db, case_id)

    available = {
        "transaction_id": case.transaction_id,
        "customer_id": case.customer_id,
        "transaction_amount": case.transaction_amount,
        "currency": case.currency,
        "transaction_channel": case.transaction_channel,
        "merchant": case.merchant,
        "transaction_location": case.transaction_location,
        # Not stored in this system — left out and reported missing.
        "transaction_timestamp": None,
        "transaction_status": None,
    }

    data = {k: v for k, v in available.items() if v is not None}
    missing = [f for f in EXPECTED_FIELDS if f not in data]

    return EvidenceResponse(
        case_id=case.case_id,
        tool_name=TOOL_NAME,
        evidence_id=make_evidence_id(TOOL_SLUG, case.case_id),
        evidence_status=status_for(data, missing),
        source_id=f"transactions:{case.transaction_id}",
        retrieved_at=utc_now(),
        data=data,
        missing_fields=missing,
    )
