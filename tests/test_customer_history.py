"""Tests for the customer history evidence endpoint and tool."""

from fastapi.testclient import TestClient

from app.models.schemas import EvidenceResponse

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"
URL = f"/cases/{REFERENCE_CASE_ID}/evidence/history"


def test_missing_customer_history(client: TestClient) -> None:
    """No history source exists — history is reported unavailable."""
    response = client.get(URL, auth=ALICE)

    assert response.status_code == 200
    body = response.json()
    assert body["tool_name"] == "customer_history"
    assert body["evidence_id"] == f"EVD-HIST-{REFERENCE_CASE_ID}"
    assert body["evidence_status"] == "unavailable"
    assert body["data"]["customer_id"] == "CUST-1024"
    # Nothing is fabricated — no dispute records exist.
    assert "previous_disputes" in body["missing_fields"]
    assert "previous_dispute_count" in body["missing_fields"]
    assert "verified_confirmations" in body["missing_fields"]


def test_nonexistent_case(client: TestClient) -> None:
    """A missing case returns 404."""
    response = client.get("/cases/BFS-FRD-9999/evidence/history", auth=ALICE)

    assert response.status_code == 404


def test_unauthorized_access(client: TestClient) -> None:
    """Requests without credentials are rejected with 401."""
    assert client.get(URL).status_code == 401


def test_cross_customer_access_prevented(client: TestClient) -> None:
    """Another customer's case cannot be read."""
    assert client.get(URL, auth=BOB).status_code == 403


def test_evidence_schema_validation(client: TestClient) -> None:
    """The response validates against the shared evidence schema."""
    parsed = EvidenceResponse.model_validate(client.get(URL, auth=ALICE).json())
    assert parsed.evidence_status.value == "unavailable"
