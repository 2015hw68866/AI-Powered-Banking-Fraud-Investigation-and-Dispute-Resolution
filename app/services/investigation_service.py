"""Investigation service: start, inspect, and resume workflow runs.

Supports two interchangeable runtimes — ``langgraph`` and
``google_adk`` — over the same normalized report schema and the same
human-governance rules, all enforced HERE at the FastAPI service layer
(the LangGraph interrupt / ADK session state are mechanisms, not
security boundaries):

- Only authenticated analyst/admin roles may submit a disposition.
- Dispositions require a rationale and record analyst identity,
  timestamp, and audit events.
- Analyst identity comes from the server-side security context,
  never from client fields.
- Duplicate investigations are rejected; failed runs may be retried.
"""

import json
from datetime import datetime, timezone
from uuid import uuid4

from langgraph.types import Command
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import record_audit_event
from app.database.models import InvestigationRun
from app.models.schemas import (
    InvestigationReport,
    InvestigationStatusResponse,
    ReviewDecision,
    ReviewDecisionRequest,
)
from app.services.evidence_common import load_case_or_raise
from app.workflows import google_adk_workflow, langgraph_workflow

SUPPORTED_RUNTIMES = {"langgraph", "google_adk"}


class InvestigationError(Exception):
    """Base error for investigation operations."""


class DuplicateInvestigationError(InvestigationError):
    """Raised when an investigation already exists for the case."""


class InvalidTransitionError(InvestigationError):
    """Raised when the workflow is not in a resumable state."""


def _thread_id_for(case_id: str) -> str:
    """Stable, unique per-execution checkpoint thread identifier."""
    return f"investigation:{case_id}:{uuid4().hex[:10]}"


def _get_run(db: Session, case_id: str) -> InvestigationRun | None:
    return db.execute(
        select(InvestigationRun).where(InvestigationRun.case_id == case_id)
    ).scalar_one_or_none()


def _graph_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _to_status_response(
    run: InvestigationRun, state_values: dict | None = None
) -> InvestigationStatusResponse:
    values = state_values or {}
    return InvestigationStatusResponse(
        case_id=run.case_id,
        runtime=run.runtime,
        workflow_status=run.workflow_status,
        review_required=run.workflow_status == "pending_human_review",
        review_priority=values.get("review_priority"),
        error_details=run.error_details,
        audit_event_ids=values.get("audit_event_ids", []),
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def start_investigation(
    db: Session, case_id: str, runtime: str, actor_id: str
) -> InvestigationStatusResponse:
    """Start an investigation for a case on the selected runtime.

    Raises:
        DuplicateInvestigationError: an active/completed run exists.
        InvestigationError: graph execution or persistence failed.
    """
    load_case_or_raise(db, case_id)

    existing = _get_run(db, case_id)
    if existing is not None and existing.workflow_status != "failed":
        raise DuplicateInvestigationError(
            f"Investigation for {case_id} already exists "
            f"(status={existing.workflow_status})"
        )

    if runtime not in SUPPORTED_RUNTIMES:
        raise InvalidTransitionError(f"Unsupported runtime: {runtime}")

    thread_id = _thread_id_for(case_id)

    if existing is None:
        run = InvestigationRun(
            case_id=case_id,
            thread_id=thread_id,
            runtime=runtime,
            workflow_status="running",
        )
        db.add(run)
    else:
        run = existing
        run.thread_id = thread_id
        run.runtime = runtime
        run.workflow_status = "running"
        run.error_details = None
        run.report_json = None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateInvestigationError(
            f"Investigation for {case_id} already exists"
        ) from exc

    record_audit_event(
        db, case_id, "investigation_started",
        f"Investigation started by {actor_id} (runtime={runtime}).",
        actor_id=actor_id,
    )
    db.commit()

    try:
        if runtime == "google_adk":
            values = _run_google_adk(case_id, actor_id, thread_id)
            interrupted = values.get("workflow_status") == "pending_human_review"
        else:
            values, interrupted = _run_langgraph(
                case_id, runtime, actor_id, thread_id
            )
    except Exception as exc:  # noqa: BLE001 — checkpoint/session failure
        run.workflow_status = "failed"
        run.error_details = f"workflow execution: {exc}"
        db.commit()
        raise InvestigationError(f"Workflow execution failed: {exc}") from exc

    run.workflow_status = (
        "pending_human_review" if interrupted else values.get("workflow_status", "failed")
    )
    run.error_details = values.get("error_details")
    if values.get("report"):
        run.report_json = json.dumps(values["report"])
    run.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return _to_status_response(run, values)


def _run_langgraph(
    case_id: str, runtime: str, actor_id: str, thread_id: str
) -> tuple[dict, bool]:
    """Invoke the LangGraph workflow; return (state_values, gated)."""
    graph = langgraph_workflow.build_graph(
        checkpointer=langgraph_workflow.get_checkpointer()
    )
    config = _graph_config(thread_id)
    graph.invoke(
        langgraph_workflow.initial_state(case_id, runtime, actor_id),
        config=config,
    )
    snapshot = graph.get_state(config)
    values = dict(snapshot.values) if snapshot else {}
    return values, bool(snapshot and snapshot.next)


def _run_google_adk(
    case_id: str, actor_id: str, thread_id: str
) -> dict:
    """Invoke the Google ADK coordinator; return final session state."""
    return google_adk_workflow.run_investigation(case_id, actor_id, thread_id)


def get_investigation(
    db: Session, case_id: str
) -> InvestigationStatusResponse:
    """Return the current investigation status for a case."""
    run = _get_run(db, case_id)
    if run is None:
        raise InvalidTransitionError("No investigation exists for this case")

    if run.runtime == "google_adk":
        values = google_adk_workflow.read_investigation_state(run.thread_id)
    else:
        graph = langgraph_workflow.build_graph(
            checkpointer=langgraph_workflow.get_checkpointer()
        )
        snapshot = graph.get_state(_graph_config(run.thread_id))
        values = dict(snapshot.values) if snapshot else {}
    return _to_status_response(run, values)


def get_investigation_report(db: Session, case_id: str) -> InvestigationReport:
    """Return the normalized investigation report for a case."""
    run = _get_run(db, case_id)
    if run is None:
        raise InvalidTransitionError("No investigation exists for this case")
    if not run.report_json:
        raise InvalidTransitionError("No report generated yet")
    return InvestigationReport.model_validate_json(run.report_json)


def submit_review(
    db: Session,
    case_id: str,
    payload: ReviewDecisionRequest,
    analyst_username: str,
) -> InvestigationStatusResponse:
    """Resume a gated workflow with an authorized analyst decision.

    The analyst identity comes from the server-side security context —
    never from a client-supplied field.

    Raises:
        InvalidTransitionError: no run, or run is not awaiting review.
        InvestigationError: resume/persistence failure.
    """
    run = _get_run(db, case_id)
    if run is None:
        raise InvalidTransitionError("No investigation exists for this case")

    # Atomic compare-and-set claim: two concurrent reviews cannot both
    # transition the run out of pending_human_review — the loser gets 409.
    # Committed immediately so the workflow's own sessions can write
    # (an uncommitted update would hold the SQLite write lock).
    claimed = db.execute(
        update(InvestigationRun)
        .where(
            InvestigationRun.id == run.id,
            InvestigationRun.workflow_status == "pending_human_review",
        )
        .values(workflow_status="reviewing")
    )
    if claimed.rowcount != 1:
        raise InvalidTransitionError(
            f"Investigation is not awaiting review "
            f"(status={run.workflow_status})"
        )
    db.commit()

    try:
        if run.runtime == "google_adk":
            return _submit_review_adk(db, run, payload, analyst_username)
        return _submit_review_langgraph(db, run, payload, analyst_username)
    except Exception:
        # Restore the gate so the disposition may be retried.
        run.workflow_status = "pending_human_review"
        db.commit()
        raise


def _apply_adk_disposition(
    db: Session,
    run: InvestigationRun,
    payload: ReviewDecisionRequest,
    analyst_username: str,
) -> None:
    """Apply an analyst routing decision for a google_adk run.

    Identical governance to the LangGraph gate node: decisions are
    investigation-routing only — approve closes, more-evidence returns
    to investigating, escalate keeps the gate armed.
    """
    case = load_case_or_raise(db, run.case_id)
    decided_at = datetime.now(timezone.utc).isoformat()

    if payload.decision == ReviewDecision.escalate:
        record_audit_event(
            db, run.case_id, "review_decision",
            f"Escalated by {analyst_username} to senior review "
            f"— {payload.rationale} ({decided_at})",
            actor_id=analyst_username,
        )
        run.workflow_status = "pending_human_review"
        return

    status_map = {
        ReviewDecision.approve_route: "closed",
        ReviewDecision.reject_route: "investigating",
        ReviewDecision.request_more_evidence: "investigating",
    }
    case.case_status = status_map.get(payload.decision, case.case_status)
    case.updated_at = datetime.now(timezone.utc)
    record_audit_event(
        db, run.case_id, "review_decision",
        f"Decision '{payload.decision.value}' by {analyst_username} "
        f"— {payload.rationale} ({decided_at})",
        actor_id=analyst_username,
    )
    record_audit_event(
        db, run.case_id, "status_changed",
        f"Status changed to {case.case_status} after analyst decision.",
        actor_id=analyst_username,
    )
    run.workflow_status = "completed"


def _submit_review_adk(
    db: Session,
    run: InvestigationRun,
    payload: ReviewDecisionRequest,
    analyst_username: str,
) -> InvestigationStatusResponse:
    _apply_adk_disposition(db, run, payload, analyst_username)
    run.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    try:
        values = google_adk_workflow.read_investigation_state(run.thread_id)
    except Exception:  # noqa: BLE001 — session read is best-effort
        values = {}
    return _to_status_response(run, values)


def _submit_review_langgraph(
    db: Session,
    run: InvestigationRun,
    payload: ReviewDecisionRequest,
    analyst_username: str,
) -> InvestigationStatusResponse:
    graph = langgraph_workflow.build_graph(
        checkpointer=langgraph_workflow.get_checkpointer()
    )
    config = _graph_config(run.thread_id)
    snapshot = graph.get_state(config)
    if not (snapshot and snapshot.next):
        raise InvalidTransitionError("Workflow is not paused at the review gate")

    resume_payload = {
        "decision": payload.decision.value,
        "rationale": payload.rationale,
        "analyst": analyst_username,
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        graph.invoke(Command(resume=resume_payload), config=config)
    except Exception as exc:  # noqa: BLE001
        raise InvestigationError(f"Workflow resume failed: {exc}") from exc

    snapshot = graph.get_state(config)
    values = dict(snapshot.values) if snapshot else {}
    still_gated = bool(snapshot and snapshot.next)

    # Escalation keeps the gate armed; other decisions complete the run.
    run.workflow_status = (
        "pending_human_review" if still_gated else values.get("workflow_status", "completed")
    )
    run.error_details = values.get("error_details")
    if values.get("report"):
        run.report_json = json.dumps(values["report"])
    run.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return _to_status_response(run, values)
