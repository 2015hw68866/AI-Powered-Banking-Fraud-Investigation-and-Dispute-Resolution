"""Authorization and concurrency tests for the analyst review endpoint."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database.database import SessionLocal
from app.database.models import InvestigationRun

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _start(client: TestClient, runtime: str = "langgraph") -> None:
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": runtime},
        auth=ALICE,
    )
    assert response.status_code == 200, response.text


def test_authorized_analyst_approval(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "approve_route",
            "rationale": "Evidence reviewed; authentication verification "
            "required before resolution.",
        },
        auth=ANALYST,
    )
    assert response.status_code == 200
    assert response.json()["workflow_status"] == "completed"


def test_valid_route_rejection(
    client: TestClient, policy_index_dir: str
) -> None:
    """reject_route returns the case to investigating and completes."""
    _start(client)
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "reject_route",
            "rationale": "Recommended route rejected; needs a different "
            "investigation path.",
        },
        auth=ANALYST,
    )
    assert response.status_code == 200
    assert response.json()["workflow_status"] == "completed"
    status = client.get(f"/cases/{REFERENCE_CASE_ID}/status", auth=ADMIN).json()
    assert status["case_status"] == "investigating"


def test_customers_cannot_review(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    payload = {"decision": "approve_route", "rationale": "should not work"}
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ALICE
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload
        ).status_code
        == 401
    )


def test_missing_rationale_rejected(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    for bad in (
        {"decision": "approve_route"},
        {"decision": "approve_route", "rationale": ""},
        {"decision": "approve_route", "rationale": "short"},
    ):
        assert (
            client.post(
                f"/cases/{REFERENCE_CASE_ID}/review", json=bad, auth=ANALYST
            ).status_code
            == 422
        )


def test_duplicate_review_prevented(
    client: TestClient, policy_index_dir: str
) -> None:
    """A decided case cannot be reviewed again."""
    _start(client)
    payload = {
        "decision": "approve_route",
        "rationale": "first decision recorded properly",
    }
    first = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ANALYST
    )
    assert first.status_code == 200
    second = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ANALYST
    )
    assert second.status_code == 409


def test_concurrent_review_conflict(
    client: TestClient, policy_index_dir: str
) -> None:
    """A run already claimed for review ('reviewing') rejects further
    dispositions — the compare-and-set makes concurrent requests safe."""
    _start(client)
    # Simulate a concurrent request having claimed the gate first.
    session = SessionLocal()
    try:
        run = session.execute(
            select(InvestigationRun).where(
                InvestigationRun.case_id == REFERENCE_CASE_ID
            )
        ).scalar_one()
        run.workflow_status = "reviewing"
        session.commit()
    finally:
        session.close()

    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "approve_route", "rationale": "too late, claimed"},
        auth=ANALYST,
    )
    assert response.status_code == 409


def test_analyst_identity_from_context(
    client: TestClient, policy_index_dir: str
) -> None:
    """The recorded actor is the authenticated analyst — never a
    client-supplied identity field."""
    _start(client)
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "approve_route",
            "rationale": "identity must come from auth context",
            "analyst": "impostor_admin",  # must be ignored
        },
        auth=ANALYST,
    )
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()
    review_events = [e for e in events if e["event_type"] == "review_decision"]
    assert review_events
    assert review_events[0]["actor_id"] == "analyst_neha"
    assert "impostor_admin" not in review_events[0]["event_description"]


def test_admin_review_allowed(
    client: TestClient, policy_index_dir: str
) -> None:
    """Admins act as authorized reviewers."""
    _start(client)
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "approve_route", "rationale": "admin review done"},
        auth=ADMIN,
    )
    assert response.status_code == 200
