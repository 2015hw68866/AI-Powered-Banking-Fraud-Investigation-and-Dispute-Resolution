"""SQLAlchemy ORM models for fraud cases and audit events.

All records in this project are synthetic and used for educational
purposes only.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.database import Base


def _utc_now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(timezone.utc)


class FraudCase(Base):
    """A registered fraud complaint / dispute case."""

    __tablename__ = "fraud_cases"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, nullable=False
    )
    customer_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    transaction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    complaint_text: Mapped[str] = mapped_column(Text, nullable=False)
    allegation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    transaction_amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    transaction_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    merchant: Mapped[str | None] = mapped_column(String(128), nullable=True)
    customer_location: Mapped[str] = mapped_column(String(128), nullable=False)
    transaction_location: Mapped[str] = mapped_column(String(128), nullable=False)
    device_recognized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authentication_status: Mapped[str] = mapped_column(String(32), nullable=False)
    case_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="submitted"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class CaseAnalysis(Base):
    """A persisted GenAI complaint analysis for auditability.

    Each POST /analyze run appends a new row; the latest row is the
    current analysis. Rows are never updated or deleted via the API.
    """

    __tablename__ = "case_analyses"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    analysis_json: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class InvestigationRun(Base):
    """Tracks one investigation workflow execution per case.

    ``case_id`` is unique — prevents duplicate investigation runs at the
    database level. ``thread_id`` is the stable LangGraph checkpoint
    thread for this execution.
    """

    __tablename__ = "investigation_runs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, nullable=False
    )
    thread_id: Mapped[str] = mapped_column(String(128), nullable=False)
    runtime: Mapped[str] = mapped_column(String(32), nullable=False)
    workflow_status: Mapped[str] = mapped_column(String(32), nullable=False)
    report_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class AuditEvent(Base):
    """Append-only audit log entry for a case.

    No API endpoint modifies or deletes audit events; entries are only
    ever inserted.
    """

    __tablename__ = "audit_events"

    event_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    case_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    event_description: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
