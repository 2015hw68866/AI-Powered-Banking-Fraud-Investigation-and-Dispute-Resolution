"""Shared helpers for the evidence tool services.

Evidence tools never fabricate data: fields that cannot be retrieved
from the case record are reported in ``missing_fields`` and the
``evidence_status`` reflects completeness.
"""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import FraudCase
from app.models.schemas import EvidenceStatus


class EvidenceToolError(Exception):
    """Base error raised by evidence tool services."""


class CaseNotFoundError(EvidenceToolError):
    """Raised when a tool is asked about a case that does not exist."""


def utc_now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(timezone.utc)


def load_case_or_raise(db: Session, case_id: str) -> FraudCase:
    """Fetch a fraud case or raise :class:`CaseNotFoundError`."""
    case = db.execute(
        select(FraudCase).where(FraudCase.case_id == case_id)
    ).scalar_one_or_none()
    if case is None:
        raise CaseNotFoundError(f"Case {case_id} not found")
    return case


def make_evidence_id(tool_slug: str, case_id: str) -> str:
    """Build a deterministic evidence ID for a tool and case."""
    return f"EVD-{tool_slug}-{case_id}"


def status_for(data: dict, missing_fields: list[str]) -> EvidenceStatus:
    """Derive evidence completeness from retrieved and missing fields."""
    if not data:
        return EvidenceStatus.unavailable
    if missing_fields:
        return EvidenceStatus.partial
    return EvidenceStatus.available
