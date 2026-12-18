"""Fraud complaint case management endpoints.

All endpoints require authentication. Authorization is enforced
server-side: customers see only their own cases, analysts only assigned
cases, and admins everything. There is no public status-update endpoint —
consequential status changes require an analyst or admin role.
"""

import json
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import (
    ROLE_ADMIN,
    ROLE_ANALYST,
    ROLE_CUSTOMER,
    DbDep,
    User,
    UserDep,
    authorize_case_access,
    get_case_or_404,
    record_audit_event,
    require_roles,
)
from app.database.models import AuditEvent, FraudCase, InvestigationRun
from app.models.schemas import (
    AuditEventResponse,
    CaseStatusUpdate,
    FraudCaseCreate,
    FraudCaseResponse,
    FraudCaseStatusResponse,
    ReviewQueueItem,
)

router = APIRouter(prefix="/cases", tags=["cases"])

CASE_ID_PREFIX = "BFS-FRD-"


def _next_case_id(db: DbDep) -> str:
    """Generate the next sequential case ID (e.g. BFS-FRD-1002)."""
    max_suffix = db.execute(
        select(func.max(FraudCase.case_id)).where(
            FraudCase.case_id.like(f"{CASE_ID_PREFIX}%")
        )
    ).scalar_one_or_none()

    next_num = 1001
    if max_suffix:
        try:
            next_num = int(max_suffix.removeprefix(CASE_ID_PREFIX)) + 1
        except ValueError:
            next_num = 1001
    return f"{CASE_ID_PREFIX}{next_num:04d}"


@router.post("", status_code=201, response_model=FraudCaseResponse)
def create_case(payload: FraudCaseCreate, db: DbDep, user: UserDep) -> FraudCase:
    """Register a new fraud complaint.

    Customers may only file complaints for their own customer ID.
    Analysts may not file complaints. Admins may file for any customer.
    """
    if user.role == ROLE_ANALYST:
        raise HTTPException(
            status_code=403, detail="Analysts cannot submit complaints"
        )
    if user.role == ROLE_CUSTOMER and payload.customer_id != user.customer_id:
        raise HTTPException(
            status_code=403,
            detail="Customers may only submit cases for their own customer ID",
        )

    case_id = payload.case_id or _next_case_id(db)

    existing = db.execute(
        select(FraudCase).where(FraudCase.case_id == case_id)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409, detail=f"Case ID {case_id} already exists"
        )

    case = FraudCase(
        case_id=case_id,
        customer_id=payload.customer_id,
        transaction_id=payload.transaction_id,
        complaint_text=payload.complaint_text,
        allegation_type=payload.allegation_type.value,
        transaction_amount=payload.transaction_amount,
        currency=payload.currency,
        transaction_channel=payload.transaction_channel,
        merchant=payload.merchant,
        customer_location=payload.customer_location,
        transaction_location=payload.transaction_location,
        device_recognized=payload.device_recognized,
        authentication_status=payload.authentication_status.value,
        case_status="submitted",
    )
    db.add(case)
    try:
        record_audit_event(
            db,
            case_id,
            "case_created",
            f"Complaint registered by {user.username} ({user.role}).",
            actor_id=user.username,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail=f"Case ID {case_id} already exists"
        ) from None
    db.refresh(case)
    return case


@router.get("", response_model=list[FraudCaseResponse])
def list_cases(db: DbDep, user: UserDep) -> list[FraudCase]:
    """List cases visible to the caller's role."""
    stmt = select(FraudCase).order_by(FraudCase.created_at)
    if user.role == ROLE_CUSTOMER:
        stmt = stmt.where(FraudCase.customer_id == user.customer_id)
    elif user.role == ROLE_ANALYST:
        stmt = stmt.where(FraudCase.case_id.in_(user.assigned_cases))
    return list(db.execute(stmt).scalars().all())


@router.get("/review-queue", response_model=list[ReviewQueueItem])
def review_queue(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(ROLE_ANALYST, ROLE_ADMIN))],
) -> list[ReviewQueueItem]:
    """List investigated cases for the human-review queue.

    Analysts see only assigned cases; admins see all. Priority and route
    come from the run's stored normalized report (advisory, never a
    verdict).
    """
    stmt = (
        select(FraudCase, InvestigationRun)
        .join(InvestigationRun, InvestigationRun.case_id == FraudCase.case_id)
        .order_by(FraudCase.created_at)
    )
    if user.role == ROLE_ANALYST:
        stmt = stmt.where(FraudCase.case_id.in_(user.assigned_cases))

    items: list[ReviewQueueItem] = []
    for case, run in db.execute(stmt).all():
        priority = route = None
        if run.report_json:
            try:
                report = json.loads(run.report_json)
                priority = report.get("review_priority")
                route = report.get("recommended_route")
            except (json.JSONDecodeError, AttributeError):
                pass
        items.append(
            ReviewQueueItem(
                case_id=case.case_id,
                customer_id=case.customer_id,
                allegation_type=case.allegation_type,
                transaction_amount=case.transaction_amount,
                currency=case.currency,
                case_status=case.case_status,
                runtime=run.runtime,
                review_priority=priority,
                recommended_route=route,
            )
        )
    return items


@router.get("/{case_id}", response_model=FraudCaseResponse)
def get_case(case_id: str, db: DbDep, user: UserDep) -> FraudCase:
    """Retrieve full complaint details (access is audited)."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    record_audit_event(
        db,
        case_id,
        "case_viewed",
        f"Case details viewed by {user.username} ({user.role}).",
        actor_id=user.username,
    )
    db.commit()
    return case


@router.get("/{case_id}/status", response_model=FraudCaseStatusResponse)
def get_case_status(case_id: str, db: DbDep, user: UserDep) -> FraudCase:
    """Retrieve the current investigation status of a case."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    return case


@router.get("/{case_id}/audit", response_model=list[AuditEventResponse])
def get_case_audit(case_id: str, db: DbDep, user: UserDep) -> list[AuditEvent]:
    """Retrieve the append-only audit history of a case."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.case_id == case_id)
        .order_by(AuditEvent.timestamp)
    )
    return list(db.execute(stmt).scalars().all())


@router.patch("/{case_id}/status", response_model=FraudCaseStatusResponse)
def update_case_status(
    case_id: str,
    payload: CaseStatusUpdate,
    db: DbDep,
    user: Annotated[User, Depends(require_roles(ROLE_ANALYST, ROLE_ADMIN))],
) -> FraudCase:
    """Transition a case status. Restricted to analysts and admins.

    Status changes are consequential dispositions and are therefore never
    exposed publicly — they require an authorized role and are audited.
    Gate-managed states are rejected here: ``pending_human_review`` is
    only set by the investigation workflow, and ``closed`` requires an
    authorized review disposition via POST /cases/{id}/review.
    """
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)

    if payload.new_status.value in ("pending_human_review", "closed"):
        raise HTTPException(
            status_code=403,
            detail=(
                f"Status '{payload.new_status.value}' is managed by the "
                "investigation workflow and requires an authorized "
                "analyst disposition via POST /cases/{case_id}/review."
            ),
        )

    old_status = case.case_status
    case.case_status = payload.new_status.value
    case.updated_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        case_id,
        "status_changed",
        f"Status changed from {old_status} to {case.case_status}"
        + (f" — reason: {payload.reason}" if payload.reason else ""),
        actor_id=user.username,
    )
    db.commit()
    db.refresh(case)
    return case
