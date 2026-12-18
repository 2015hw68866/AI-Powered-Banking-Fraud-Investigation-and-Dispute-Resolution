"""API-level tests for the investigation endpoints."""

from fastapi.testclient import TestClient

from app.models.schemas import InvestigationReport

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def test_start_investigation_endpoint(
    client: TestClient, policy_index_dir: str
) -> None:
    """POST /investigate starts a run and pauses at the review gate."""
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["workflow_status"] == "pending_human_review"
    assert body["runtime"] == "langgraph"


def test_get_investigation_status(
    client: TestClient, policy_index_dir: str
) -> None:
    """GET /investigation returns run status."""
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    response = client.get(f"/cases/{REFERENCE_CASE_ID}/investigation", auth=ALICE)

    assert response.status_code == 200
    assert response.json()["workflow_status"] == "pending_human_review"
    assert response.json()["review_required"] is True


def test_get_investigation_report(
    client: TestClient, policy_index_dir: str
) -> None:
    """GET /investigation/report returns the normalized schema."""
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    response = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    )

    assert response.status_code == 200
    parsed = InvestigationReport.model_validate(response.json())
    assert parsed.review_required is True


def test_duplicate_investigation_prevention(
    client: TestClient, policy_index_dir: str
) -> None:
    """A second investigation for the same case is rejected with 409."""
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )

    assert response.status_code == 409


def test_unauthorized_investigation(client: TestClient) -> None:
    """Unauthenticated requests are rejected."""
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
    )
    assert response.status_code == 401


def test_cross_customer_investigation_prevented(client: TestClient) -> None:
    """Another customer cannot start an investigation on this case."""
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=BOB,
    )
    assert response.status_code == 403


def test_investigation_case_not_found(client: TestClient) -> None:
    """A missing case returns 404."""
    response = client.post(
        "/cases/BFS-FRD-9999/investigate",
        json={"runtime": "langgraph"},
        auth=ADMIN,
    )
    assert response.status_code == 404


def test_investigation_status_not_found(client: TestClient) -> None:
    """No run exists yet → 404 on status lookup."""
    response = client.get(f"/cases/{REFERENCE_CASE_ID}/investigation", auth=ALICE)
    assert response.status_code == 404


def test_investigation_audit_events(
    client: TestClient, policy_index_dir: str
) -> None:
    """Starting an investigation is recorded in the audit log."""
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE).json()
    assert any(e["event_type"] == "investigation_started" for e in events)
