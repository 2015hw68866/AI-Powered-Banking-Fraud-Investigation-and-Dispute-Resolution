"""Evidence retrieval endpoints for fraud cases.

Each endpoint delegates to an evidence tool service and returns a
structured evidence envelope. All endpoints require authentication,
enforce case-level authorization, and record audit events. Failures are
distinguished clearly:

- 401: missing/invalid credentials
- 403: authenticated but not allowed to access this case
- 404: case does not exist
- 500: evidence tool / service failure

Missing evidence is never fabricated — it is reported inside the
evidence envelope (``evidence_status`` + ``missing_fields``).
"""

from fastapi import APIRouter, HTTPException

from app.api.deps import (
    DbDep,
    UserDep,
    authorize_case_access,
    get_case_or_404,
    record_audit_event,
)
from app.models.schemas import EvidenceResponse, RiskAnalysisResponse
from app.services import (
    customer_history_service,
    device_service,
    risk_indicator_service,
    transaction_service,
)
from app.services.evidence_common import CaseNotFoundError

router = APIRouter(prefix="/cases/{case_id}/evidence", tags=["evidence"])


def _run_tool(case_id: str, db: DbDep, user: UserDep, tool_name: str, fn):
    """Authorize access, invoke an evidence tool, and audit the call."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        evidence = fn(db, case_id)
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500, detail="Evidence service failure"
        ) from None
    record_audit_event(
        db,
        case_id,
        "evidence_retrieved",
        f"{tool_name} evidence {evidence.evidence_id} retrieved by "
        f"{user.username} ({user.role}).",
        actor_id=user.username,
    )
    db.commit()
    return evidence


@router.get("/transaction", response_model=EvidenceResponse)
def transaction_evidence(case_id: str, db: DbDep, user: UserDep) -> EvidenceResponse:
    """Retrieve transaction evidence for a case."""
    return _run_tool(
        case_id, db, user, "transaction",
        transaction_service.get_transaction_evidence,
    )


@router.get("/device", response_model=EvidenceResponse)
def device_evidence(case_id: str, db: DbDep, user: UserDep) -> EvidenceResponse:
    """Retrieve device and authentication evidence for a case."""
    return _run_tool(
        case_id, db, user, "device",
        device_service.get_device_evidence,
    )


@router.get("/history", response_model=EvidenceResponse)
def customer_history_evidence(
    case_id: str, db: DbDep, user: UserDep
) -> EvidenceResponse:
    """Retrieve customer dispute history evidence for a case."""
    return _run_tool(
        case_id, db, user, "customer_history",
        customer_history_service.get_customer_history,
    )


@router.get("/risk", response_model=RiskAnalysisResponse)
def risk_indicators(case_id: str, db: DbDep, user: UserDep) -> RiskAnalysisResponse:
    """Analyze risk indicators for a case.

    Returns observed indicators with supporting evidence IDs,
    contradictions, missing evidence, and a suggested review priority —
    never a fraud verdict.
    """
    return _run_tool(
        case_id, db, user, "risk_indicators",
        risk_indicator_service.analyze_risk_indicators,
    )
