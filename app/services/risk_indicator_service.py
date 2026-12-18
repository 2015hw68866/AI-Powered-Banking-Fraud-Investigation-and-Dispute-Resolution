"""Risk indicator analysis tool.

Aggregates the transaction, device, and customer-history evidence tools
to surface *signals* for analyst review — location mismatches,
unrecognized devices, unconfirmed authentication, dispute-history
indicators, and missing/contradictory information.

The suggested review priority is a triage hint only. It is NOT a fraud
verdict: this tool never claims fraud = true/false, never approves
refunds, never freezes accounts, and never makes final decisions.
"""

from sqlalchemy.orm import Session

from app.models.schemas import (
    EvidenceStatus,
    ReviewPriority,
    RiskAnalysisResponse,
    RiskIndicator,
)
from app.services import (
    customer_history_service,
    device_service,
    transaction_service,
)
from app.services.evidence_common import (
    load_case_or_raise,
    make_evidence_id,
    utc_now,
)

TOOL_NAME = "risk_indicators"
TOOL_SLUG = "RISK"


def _suggest_priority(indicator_count: int) -> ReviewPriority:
    """Map indicator count to a suggested triage priority."""
    if indicator_count >= 3:
        return ReviewPriority.high
    if indicator_count == 2:
        return ReviewPriority.medium
    return ReviewPriority.low


def analyze_risk_indicators(db: Session, case_id: str) -> RiskAnalysisResponse:
    """Analyze risk indicators for a case using available evidence.

    Args:
        db: Database session.
        case_id: Public case identifier (e.g. BFS-FRD-1001).

    Returns:
        RiskAnalysisResponse with observed indicators, the evidence IDs
        supporting each, contradictions, missing evidence, and a
        suggested review priority.

    Raises:
        CaseNotFoundError: If the case does not exist.
    """
    case = load_case_or_raise(db, case_id)

    txn = transaction_service.get_transaction_evidence(db, case_id)
    dev = device_service.get_device_evidence(db, case_id)
    hist = customer_history_service.get_customer_history(db, case_id)

    indicators: list[RiskIndicator] = []
    contradictions: list[str] = []
    missing_evidence: list[str] = []

    # --- Location mismatch -------------------------------------------------
    customer_location = case.customer_location
    transaction_location = txn.data.get("transaction_location")
    if customer_location and transaction_location:
        if customer_location != transaction_location:
            indicators.append(
                RiskIndicator(
                    name="location_mismatch",
                    description=(
                        f"Customer location {customer_location} differs from "
                        f"transaction location {transaction_location}."
                    ),
                    evidence_ids=[txn.evidence_id],
                )
            )
    else:
        missing_evidence.append("customer_location/transaction_location")

    # --- Device recognition ------------------------------------------------
    device_recognized = dev.data.get("device_recognized")
    if device_recognized is None:
        missing_evidence.append("device_recognized")
    elif device_recognized is False:
        indicators.append(
            RiskIndicator(
                name="unrecognized_device",
                description="Device was not recognized by the bank.",
                evidence_ids=[dev.evidence_id],
            )
        )

    # --- Authentication ----------------------------------------------------
    auth_status = dev.data.get("authentication_status")
    if auth_status is None:
        missing_evidence.append("authentication_status")
    elif auth_status != "confirmed":
        indicators.append(
            RiskIndicator(
                name="authentication_not_confirmed",
                description=f"Authentication status is '{auth_status}'.",
                evidence_ids=[dev.evidence_id],
            )
        )
        if device_recognized is True:
            contradictions.append(
                "Device was recognized but authentication was not confirmed."
            )

    # --- Previous disputes (only when history exists — never fabricated) ---
    if hist.evidence_status == EvidenceStatus.unavailable:
        missing_evidence.append("customer_history")
    else:
        prev_count = hist.data.get("previous_dispute_count")
        if isinstance(prev_count, int) and prev_count > 0:
            indicators.append(
                RiskIndicator(
                    name="previous_disputes",
                    description=(
                        f"Customer has {prev_count} previous dispute(s)."
                    ),
                    evidence_ids=[hist.evidence_id],
                )
            )

    # --- Missing fields reported by each tool ------------------------------
    for source in (txn, dev, hist):
        missing_evidence.extend(
            f"{source.tool_name}:{field}" for field in source.missing_fields
        )

    data = {
        "indicators": [i.name for i in indicators],
        "contradictions": contradictions,
        "missing_evidence": missing_evidence,
        "review_priority": _suggest_priority(len(indicators)).value,
        "note": "Suggested review priority is not a fraud verdict.",
    }

    return RiskAnalysisResponse(
        case_id=case.case_id,
        tool_name=TOOL_NAME,
        evidence_id=make_evidence_id(TOOL_SLUG, case.case_id),
        evidence_status=EvidenceStatus.available,
        source_id=f"risk_analysis:{case.case_id}",
        retrieved_at=utc_now(),
        data=data,
        missing_fields=missing_evidence,
        indicators=indicators,
        contradictions=contradictions,
        missing_evidence=missing_evidence,
        review_priority=_suggest_priority(len(indicators)),
    )
