"""Tests for the device evidence endpoint and tool."""

from fastapi.testclient import TestClient

from app.models.schemas import EvidenceResponse

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"
URL = f"/cases/{REFERENCE_CASE_ID}/evidence/device"


def test_device_evidence_retrieval(client: TestClient) -> None:
    """Device signals are retrieved for the reference case."""
    response = client.get(URL, auth=ALICE)

    assert response.status_code == 200
    body = response.json()
    assert body["tool_name"] == "device_evidence"
    assert body["evidence_id"] == f"EVD-DEV-{REFERENCE_CASE_ID}"
    assert body["evidence_status"] == "partial"
    data = body["data"]
    assert data["device_recognized"] is False
    assert data["authentication_status"] == "not_confirmed"


def test_missing_authentication_evidence(client: TestClient) -> None:
    """Login evidence and device identifiers are explicitly missing."""
    body = client.get(URL, auth=ALICE).json()

    missing = body["missing_fields"]
    assert "login_evidence" in missing
    assert "device_identifier" in missing
    assert "event_timestamps" in missing
    assert "login_evidence" not in body["data"]


def test_nonexistent_case(client: TestClient) -> None:
    """A missing case returns 404."""
    response = client.get("/cases/BFS-FRD-9999/evidence/device", auth=ALICE)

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
    assert parsed.data["device_recognized"] is False
