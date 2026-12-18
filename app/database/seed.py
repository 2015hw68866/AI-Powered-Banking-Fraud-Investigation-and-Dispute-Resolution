"""Idempotent seeding of the synthetic reference case.

The reference case BFS-FRD-1001 is fictional training data used for
development and tests. Calling :func:`seed_reference_case` repeatedly is
safe — it inserts the case only if it does not already exist.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.database import SessionLocal
from app.database.models import AuditEvent, FraudCase

REFERENCE_CASE = {
    "case_id": "BFS-FRD-1001",
    "customer_id": "CUST-1024",
    "transaction_id": "TXN-98765",
    "complaint_text": (
        "I did not authorize this online card transaction. "
        "I was in Bengaluru, but the transaction appears "
        "to have originated from Mumbai."
    ),
    "allegation_type": "unauthorized",
    "transaction_amount": 45000.0,
    "currency": "INR",
    "transaction_channel": "online_card",
    "merchant": None,
    "customer_location": "Bengaluru",
    "transaction_location": "Mumbai",
    "device_recognized": False,
    "authentication_status": "not_confirmed",
    "case_status": "submitted",
}


def seed_reference_case(db: Session | None = None) -> bool:
    """Insert the synthetic reference case if missing.

    Args:
        db: Optional existing session. When omitted, a new session is
            opened and closed inside this function.

    Returns:
        True if the case was inserted, False if it already existed.
    """
    own_session = db is None
    session = db or SessionLocal()
    try:
        exists = session.execute(
            select(FraudCase.id).where(
                FraudCase.case_id == REFERENCE_CASE["case_id"]
            )
        ).scalar_one_or_none()
        if exists is not None:
            return False

        session.add(FraudCase(**REFERENCE_CASE))
        session.add(
            AuditEvent(
                case_id=REFERENCE_CASE["case_id"],
                event_type="case_created",
                event_description="Synthetic reference case seeded.",
                actor_id="system",
            )
        )
        session.commit()
        return True
    finally:
        if own_session:
            session.close()
