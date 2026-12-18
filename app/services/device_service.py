"""Device evidence tool.

Retrieves device recognition and authentication signals recorded on the
fraud case. Login events, device identifiers, and event timestamps are
not stored in this system and are explicitly reported as missing.

An unrecognized device or unconfirmed authentication is a *signal* for
analyst review — it does not by itself prove fraudulent activity.
"""

from sqlalchemy.orm import Session

from app.models.schemas import EvidenceResponse
from app.services.evidence_common import (
    load_case_or_raise,
    make_evidence_id,
    status_for,
    utc_now,
)

TOOL_NAME = "device_evidence"
TOOL_SLUG = "DEV"

EXPECTED_FIELDS = [
    "device_recognized",
    "authentication_status",
    "login_evidence",
    "device_identifier",
    "event_timestamps",
]


def get_device_evidence(db: Session, case_id: str) -> EvidenceResponse:
    """Retrieve device and authentication evidence for a case.

    Args:
        db: Database session.
        case_id: Public case identifier (e.g. BFS-FRD-1001).

    Returns:
        EvidenceResponse with the signals stored on the case record.
        ``login_evidence``, ``device_identifier`` and
        ``event_timestamps`` are always reported missing — this system
        does not store them.

    Raises:
        CaseNotFoundError: If the case does not exist.
    """
    case = load_case_or_raise(db, case_id)

    available = {
        "device_recognized": case.device_recognized,
        "authentication_status": case.authentication_status,
        # Not stored in this system — left out and reported missing.
        "login_evidence": None,
        "device_identifier": None,
        "event_timestamps": None,
    }

    data = {k: v for k, v in available.items() if v is not None}
    missing = [f for f in EXPECTED_FIELDS if f not in data]

    return EvidenceResponse(
        case_id=case.case_id,
        tool_name=TOOL_NAME,
        evidence_id=make_evidence_id(TOOL_SLUG, case.case_id),
        evidence_status=status_for(data, missing),
        source_id=f"device_signals:{case.case_id}",
        retrieved_at=utc_now(),
        data=data,
        missing_fields=missing,
    )
