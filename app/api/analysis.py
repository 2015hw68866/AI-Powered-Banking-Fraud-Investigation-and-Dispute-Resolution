"""GenAI endpoints: complaint analysis and policy search.

All endpoints require authentication and enforce case-level
authorization. Failures map to distinct status codes:

- 401 unauthenticated, 403 forbidden, 404 unknown case / no analysis
- 502 the LLM produced output that failed validation (after one retry)
- 503 the LLM or embedding provider is unavailable

Analysis results are persisted for auditability; policy searches and
analyses are recorded in the append-only audit log. Model credentials
are never exposed.
"""

from fastapi import APIRouter, HTTPException

from app.api.deps import (
    DbDep,
    UserDep,
    authorize_case_access,
    get_case_or_404,
    record_audit_event,
)
from app.models.schemas import (
    ComplaintAnalysis,
    PolicySearchRequest,
    PolicySearchResponse,
)
from app.services import complaint_analyzer, llm_client, policy_rag
from app.services.embeddings import EmbeddingUnavailableError
from app.services.evidence_common import CaseNotFoundError

router = APIRouter(prefix="/cases/{case_id}", tags=["genai"])


@router.post("/analyze", status_code=200, response_model=ComplaintAnalysis)
def analyze_complaint(case_id: str, db: DbDep, user: UserDep) -> ComplaintAnalysis:
    """Run GenAI analysis on a stored complaint and persist the result."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        analysis = complaint_analyzer.analyze_complaint(db, case_id)
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    except llm_client.LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except llm_client.LLMInvalidResponseError as exc:
        record_audit_event(
            db,
            case_id,
            "complaint_analysis_failed",
            f"Complaint analysis failed for {user.username}: invalid model output.",
            actor_id=user.username,
        )
        db.commit()
        raise HTTPException(
            status_code=502, detail="Analysis failed validation"
        ) from exc
    record_audit_event(
        db,
        case_id,
        "complaint_analyzed",
        f"Complaint analyzed by {user.username} ({user.role}) "
        f"with model {analysis.model_name}.",
        actor_id=user.username,
    )
    db.commit()
    return analysis


@router.get("/analysis", response_model=ComplaintAnalysis)
def get_latest_analysis(case_id: str, db: DbDep, user: UserDep) -> ComplaintAnalysis:
    """Retrieve the latest persisted complaint analysis for a case."""
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    analysis = complaint_analyzer.get_latest_analysis(db, case_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="No analysis found")
    return analysis


@router.post("/policies/search", response_model=PolicySearchResponse)
def search_policies(
    case_id: str, payload: PolicySearchRequest, db: DbDep, user: UserDep
) -> PolicySearchResponse:
    """Retrieve policy passages relevant to the query for a case.

    Abstains explicitly when the index is empty/missing or nothing meets
    the relevance threshold — no citations are ever fabricated.
    """
    case = get_case_or_404(db, case_id)
    authorize_case_access(user, case)
    try:
        result = policy_rag.retrieve_policy(
            db, case_id, payload.query, top_k=payload.top_k
        )
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    except EmbeddingUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    record_audit_event(
        db,
        case_id,
        "policy_search",
        f"Policy search by {user.username} ({user.role}), "
        f"abstained={result.abstained}.",
        actor_id=user.username,
    )
    db.commit()
    return result
