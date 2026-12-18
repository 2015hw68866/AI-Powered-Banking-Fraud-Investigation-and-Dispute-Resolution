"""Shared helpers for the Google ADK investigation agents.

Every specialized agent is a deterministic :class:`BaseAgent` — it
invokes the *existing* read-only services (no LLM delegation) and
writes results into session state via ``EventActions.state_delta``.
Agents hold no refund/freeze/verdict capabilities; the human-review
gate is enforced upstream at the FastAPI service layer.
"""

from collections.abc import AsyncGenerator
from typing import Any

from google.adk.agents import BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types

from app.api.deps import record_audit_event
from app.database.database import SessionLocal

WORKFLOW_ACTOR = "google-adk-workflow"


def record_case_audit(
    case_id: str, event_type: str, description: str, actor_id: str
) -> str:
    """Record an audit event for the case; returns the event id."""
    session = SessionLocal()
    try:
        event = record_audit_event(
            session, case_id, event_type, description, actor_id=actor_id
        )
        session.commit()
        return event.event_id
    finally:
        session.close()


class ServiceBackedAgent(BaseAgent):
    """Deterministic agent that calls an existing service function.

    - Skips work when the workflow is already ``failed``.
    - Converts service failures into ``workflow_status=failed`` +
      ``error_details`` state instead of crashing the pipeline.
    - Emits a single ``Event`` carrying the state delta.
    """

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        state = dict(ctx.session.state)
        if state.get("workflow_status") == "failed":
            yield self._event(ctx, f"{self.name}: skipped (workflow failed)")
            return
        try:
            delta = self.execute(ctx, state)
        except Exception as exc:  # noqa: BLE001 — fail safely
            delta = {
                "workflow_status": "failed",
                "error_details": f"{self.name}: {exc}",
            }
        yield self._event(ctx, f"{self.name} completed", state_delta=delta)

    def execute(
        self, ctx: InvocationContext, state: dict[str, Any]
    ) -> dict[str, Any]:
        """Run the service call and return the session-state delta."""
        raise NotImplementedError

    def _event(
        self,
        ctx: InvocationContext,
        text: str,
        state_delta: dict[str, Any] | None = None,
    ) -> Event:
        return Event(
            invocation_id=ctx.invocation_id,
            author=self.name,
            branch=ctx.branch,
            content=types.Content(
                role="model", parts=[types.Part(text=text)]
            ),
            actions=EventActions(state_delta=state_delta or {}),
        )

    # -- state helpers ---------------------------------------------------

    @staticmethod
    def merged_list(
        state: dict[str, Any], key: str, additions: list[str]
    ) -> list[str]:
        """State deltas replace values — merge lists manually."""
        return [*state.get(key, []), *additions]

    def audit(
        self, state: dict[str, Any], description: str
    ) -> tuple[str, dict[str, Any]]:
        """Write an audit event; return (event_id, partial delta)."""
        actor = state.get("actor_id") or WORKFLOW_ACTOR
        event_id = record_case_audit(
            state["case_id"], "investigation_node", description, actor
        )
        return event_id, {
            "audit_event_ids": self.merged_list(
                state, "audit_event_ids", [event_id]
            )
        }
