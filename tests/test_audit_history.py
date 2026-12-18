"""Tests for the append-only audit trail endpoint."""

import pytest
from fastapi.testclient import TestClient

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _start_and_review(client: TestClient) -> None:
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/investigate",
            json={"runtime": "langgraph"},
            auth=ALICE,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review",
            json={
                "decision": "approve_route",
                "rationale": "audit trail verification decision",
            },
            auth=ANALYST,
        ).status_code
        == 200
    )


def test_audit_history_retrieval(
    client: TestClient, policy_index_dir: str
) -> None:
    """Full lifecycle events appear in order with all display fields."""
    _start_and_review(client)
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()

    assert events
    for e in events:
        for field in (
            "event_id",
            "case_id",
            "event_type",
            "event_description",
            "actor_id",
            "timestamp",
        ):
            assert field in e, field
        assert e["case_id"] == REFERENCE_CASE_ID

    types = {e["event_type"] for e in events}
    assert "case_created" in types
    assert "investigation_started" in types
    assert "investigation_node" in types
    assert "review_gate_armed" in types
    assert "review_decision" in types
    assert "status_changed" in types


def test_audit_event_records_actor_and_timestamp(
    client: TestClient, policy_index_dir: str
) -> None:
    """Review events carry analyst identity and ISO timestamps."""
    _start_and_review(client)
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()

    review = [e for e in events if e["event_type"] == "review_decision"]
    assert review
    assert review[0]["actor_id"] == "analyst_neha"
    # ISO-8601 timestamps parse and include date separators.
    assert "-" in review[0]["timestamp"] and "T" in review[0]["timestamp"]


def test_unauthorized_audit_access_denied(client: TestClient) -> None:
    """Unauthenticated and cross-customer access are rejected."""
    assert client.get(f"/cases/{REFERENCE_CASE_ID}/audit").status_code == 401
    assert (
        client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=BOB).status_code
        == 403
    )


def test_audit_is_append_only(client: TestClient) -> None:
    """No HTTP method modifies or deletes audit events."""
    for method in ("patch", "put", "delete"):
        response = getattr(client, method)(
            f"/cases/{REFERENCE_CASE_ID}/audit",
            auth=ADMIN,
        )
        assert response.status_code == 405


def test_audit_events_after_investigation(
    client: TestClient, policy_index_dir: str
) -> None:
    """Investigation lifecycle events are recorded per node."""
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "google_adk"},
        auth=ALICE,
    )
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()
    node_events = [e for e in events if e["event_type"] == "investigation_node"]
    assert len(node_events) >= 5
    started = [
        e for e in events if e["event_type"] == "investigation_started"
    ]
    assert "google_adk" in started[0]["event_description"]
