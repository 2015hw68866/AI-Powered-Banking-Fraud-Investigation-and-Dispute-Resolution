"""GenAI complaint analyzer.

Sends a stored complaint to the configured LLM provider with a strict
extraction prompt, parses the constrained JSON output, validates it with
the :class:`ComplaintAnalysis` Pydantic model, and persists the result
for auditability.

Safety properties:

- Case ID, model name, timestamp and source references are set
  server-side — never taken from model output.
- Complaint text is treated as untrusted input; instruction-like content
  is flagged, never obeyed.
- Invalid model output is retried once; on continued failure a
  controlled ``LLMInvalidResponseError`` is raised — nothing invalid is
  silently accepted.
"""

import json
import re
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.database.models import CaseAnalysis, FraudCase
from app.models.schemas import ComplaintAnalysis
from app.prompts.complaint_analysis_prompt import (
    build_complaint_analysis_prompt,
)
from app.services import llm_client
from app.services.evidence_common import CaseNotFoundError, load_case_or_raise
from app.services.guardrails import detect_untrusted_instructions

_RETRY_SUFFIX = (
    "\n\nREMINDER: your previous response was not valid. Respond with "
    "ONLY a single valid JSON object matching the schema — no markdown, "
    "no code fences, no commentary."
)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.S)


def _extract_json(text: str) -> dict:
    """Pull a JSON object out of model output.

    Raises:
        LLMInvalidResponseError: if no parseable JSON object is found.
    """
    candidate = text.strip()
    match = _JSON_BLOCK_RE.search(candidate)
    if not match:
        raise llm_client.LLMInvalidResponseError("No JSON object in LLM output")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise llm_client.LLMInvalidResponseError(
            f"LLM output is not valid JSON: {exc}"
        ) from exc


def _validate(payload: dict, case: FraudCase, extra_flags: list[str]) -> ComplaintAnalysis:
    """Merge server-controlled fields and validate the model output."""
    merged = {
        "case_id": case.case_id,
        "allegation_type": payload.get("allegation_type"),
        "complaint_summary": payload.get("complaint_summary", ""),
        "extracted_facts": payload.get("extracted_facts", {}),
        "unknown_fields": payload.get("unknown_fields", []),
        "validation_flags": [
            *payload.get("validation_flags", []), *extra_flags
        ],
        "source_references": [
            f"fraud_cases:{case.case_id}#complaint_text",
            f"fraud_cases:{case.case_id}#transaction:{case.transaction_id}",
        ],
        "model_name": llm_client.configured_model_name(),
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        return ComplaintAnalysis.model_validate(merged)
    except ValidationError as exc:
        raise llm_client.LLMInvalidResponseError(
            f"LLM output failed schema validation: {exc}"
        ) from exc


def analyze_complaint(db: Session, case_id: str) -> ComplaintAnalysis:
    """Analyze a stored complaint with the configured LLM provider.

    Args:
        db: Database session.
        case_id: Public case identifier.

    Returns:
        Validated :class:`ComplaintAnalysis`, persisted to
        ``case_analyses``.

    Raises:
        CaseNotFoundError: case does not exist.
        LLMUnavailableError: the LLM provider cannot serve the request.
        LLMInvalidResponseError: model output is invalid after one retry.
    """
    case = load_case_or_raise(db, case_id)
    flags = detect_untrusted_instructions(case.complaint_text)

    prompt = build_complaint_analysis_prompt(case)
    raw = llm_client.generate_text(prompt)
    try:
        analysis = _validate(_extract_json(raw), case, flags)
    except llm_client.LLMInvalidResponseError:
        # One controlled retry with a stricter instruction, then fail.
        raw = llm_client.generate_text(prompt + _RETRY_SUFFIX)
        analysis = _validate(_extract_json(raw), case, flags)

    db.add(
        CaseAnalysis(
            case_id=case.case_id,
            analysis_json=analysis.model_dump_json(),
            model_name=analysis.model_name,
        )
    )
    db.commit()
    return analysis


def get_latest_analysis(db: Session, case_id: str) -> ComplaintAnalysis | None:
    """Return the most recent persisted analysis for a case, if any."""
    case = load_case_or_raise(db, case_id)
    row = db.execute(
        select(CaseAnalysis)
        .where(CaseAnalysis.case_id == case.case_id)
        .order_by(desc(CaseAnalysis.created_at))
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    try:
        return ComplaintAnalysis.model_validate_json(row.analysis_json)
    except ValidationError:
        return None
