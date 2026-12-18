"""Google ADK investigation workflow.

Runs the ``adk_investigation_coordinator`` SequentialAgent via an ADK
``Runner`` over a durable ``DatabaseSessionService`` (SQLite), so the
session state survives restarts just like LangGraph checkpoints.

This module contains NO human-review bypass: after the pipeline arms
the gate, the run stays ``pending_human_review`` until the shared
service-layer review endpoint applies an authorized analyst decision.
"""

import asyncio
import os
from typing import Any

from dotenv import load_dotenv
from google.adk.runners import Runner
from google.adk.sessions import (
    BaseSessionService,
    DatabaseSessionService,
    InMemorySessionService,
)
from google.genai import types

from app.agents.adk_coordinator import build_coordinator

load_dotenv()

APP_NAME = "fintrust_investigation"
RUNTIME = "google_adk"
DEFAULT_SESSION_DB = "data/adk_sessions.db"

# Sessions are namespaced under a single workflow user — actor identity
# is kept in state/audit; authorization is enforced at FastAPI, not here.
SESSION_USER = "fintrust-workflow"

_session_service: BaseSessionService | None = None


def _session_db_url() -> str:
    path = os.getenv("ADK_SESSION_DB", DEFAULT_SESSION_DB)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return f"sqlite+aiosqlite:///{path}"


def get_session_service() -> BaseSessionService:
    """Process-wide ADK session service (durable SQLite by default)."""
    global _session_service
    if _session_service is None:
        try:
            _session_service = DatabaseSessionService(db_url=_session_db_url())
        except Exception:  # noqa: BLE001 — fall back to in-memory
            _session_service = InMemorySessionService()
    return _session_service


def session_id_for(thread_id: str) -> str:
    """Map an investigation thread id to an ADK session id."""
    return thread_id.replace(":", "-")


def initial_state(case_id: str, actor_id: str) -> dict[str, Any]:
    """Initial session state — mirrors InvestigationState keys."""
    return {
        "case_id": case_id,
        "runtime": RUNTIME,
        "actor_id": actor_id,
        "complaint_analysis": None,
        "transaction_evidence": None,
        "device_evidence": None,
        "customer_history": None,
        "risk_indicators": None,
        "policy_citations": [],
        "missing_evidence": [],
        "contradictions": [],
        "recommendation": None,
        "review_priority": None,
        "review_required": False,
        "review_decision": None,
        "report": None,
        "workflow_status": "running",
        "error_details": None,
        "audit_event_ids": [],
    }


async def _run_pipeline(
    case_id: str, actor_id: str, thread_id: str
) -> dict[str, Any]:
    """Create (or fetch) the session and run the coordinator."""
    service = get_session_service()
    session_id = session_id_for(thread_id)

    session = await service.get_session(
        app_name=APP_NAME, user_id=SESSION_USER, session_id=session_id
    )
    if session is None:
        session = await service.create_session(
            app_name=APP_NAME,
            user_id=SESSION_USER,
            session_id=session_id,
            state=initial_state(case_id, actor_id),
        )

    runner = Runner(
        app_name=APP_NAME,
        agent=build_coordinator(),
        session_service=service,
    )
    trigger = types.Content(
        role="user",
        parts=[
            types.Part(
                text=(
                    f"Investigate case {case_id}. Collect evidence, "
                    "cite policies, and prepare a review recommendation. "
                    "Never decide fraud, refunds or freezes."
                )
            )
        ],
    )
    async for _event in runner.run_async(
        user_id=SESSION_USER, session_id=session_id, new_message=trigger
    ):
        pass  # state deltas are applied to the session as events stream

    final = await service.get_session(
        app_name=APP_NAME, user_id=SESSION_USER, session_id=session_id
    )
    return dict(final.state) if final else {}


async def _read_state(thread_id: str) -> dict[str, Any]:
    service = get_session_service()
    session = await service.get_session(
        app_name=APP_NAME,
        user_id=SESSION_USER,
        session_id=session_id_for(thread_id),
    )
    return dict(session.state) if session else {}


def run_investigation(
    case_id: str, actor_id: str, thread_id: str
) -> dict[str, Any]:
    """Synchronous entry point used by the service layer."""
    return asyncio.run(_run_pipeline(case_id, actor_id, thread_id))


def read_investigation_state(thread_id: str) -> dict[str, Any]:
    """Read persisted session state for status/report endpoints."""
    return asyncio.run(_read_state(thread_id))
