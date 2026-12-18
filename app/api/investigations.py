"""Investigation workflow endpoints (LangGraph runtime).

Governance is enforced at this service layer — never delegated to the
graph, the UI, or prompt instructions:

- ``POST /cases/{id}/investigate``: any role with case access.
- ``GET`` status/report: any role with case access.
- ``POST /cases/{id}/review``: analyst/admin only, with case access,
  a required rationale, and the analyst identity taken from the
  authenticated security context — never from the request body.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import (
    ROLE_ADMIN,
    ROLE_ANALYST,
    DbDep,
    User,
    UserDep,
    authorize_case_access,
    get_case_or_404,
    require_roles,
)
from app.models.schemas import (
    InvestigationReport,
    InvestigationStartRequest,
    InvestigationStatusResponse,
    ReviewDecisionRequest,
)
from app.services import investigation_service
from app.services.evidence_common import CaseNotFoundError
from app.services.investigation_service import (
    DuplicateInvestigationError,
    InvalidTransitionError,
    InvestigationError,
)

router = APIRouter(prefix="/cases/{case_id}", tags=["investigation"])


@router.post("/investigate", status_code=200, response_model=InvestigationStatusResponse)
def start_investigation(
    case_id: str, payload: InvestigationStartRequest, db: DbDep, user: UserDep
) -> InvestigationStatusResponse:
    """Start a LangGraph investigation for a case (idempotent per case)."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        return investigation_service.start_investigation(
            db, case_id, payload.runtime, actor_id=user.username
        )
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    except DuplicateInvestigationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except InvestigationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None


@router.get("/investigation", response_model=InvestigationStatusResponse)
def get_investigation(case_id: str, db: DbDep, user: UserDep) -> InvestigationStatusResponse:
    """Retrieve investigation status for a case."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        return investigation_service.get_investigation(db, case_id)
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/investigation/report", response_model=InvestigationReport)
def get_investigation_report(case_id: str, db: DbDep, user: UserDep) -> InvestigationReport:
    """Retrieve the normalized investigation report."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        return investigation_service.get_investigation_report(db, case_id)
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/review", response_model=InvestigationStatusResponse)
def submit_review(
    case_id: str,
    payload: ReviewDecisionRequest,
    db: DbDep,
    user: Annotated[User, Depends(require_roles(ROLE_ANALYST, ROLE_ADMIN))],
) -> InvestigationStatusResponse:
    """Submit an analyst disposition to resume a gated workflow.

    The analyst identity is taken from the authenticated security
    context — client-supplied identity fields are never trusted.
    """
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        return investigation_service.submit_review(
            db, case_id, payload, analyst_username=user.username
        )
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except InvestigationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
