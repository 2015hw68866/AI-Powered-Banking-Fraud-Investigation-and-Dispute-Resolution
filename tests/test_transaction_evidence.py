"""Tests for the transaction evidence endpoint and tool."""

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import EvidenceResponse
from app.services import transaction_service

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"
URL = f"/cases/{REFERENCE_CASE_ID}/evidence/transaction"


def test_valid_transaction_evidence(client: TestClient) -> None:
    """Transaction evidence is retrieved for the reference case."""
    response = client.get(URL, auth=ALICE)

    assert response.status_code == 200
    body = response.json()
    assert body["case_id"] == REFERENCE_CASE_ID
    assert body["tool_name"] == "transaction_evidence"
    assert body["evidence_id"] == f"EVD-TXN-{REFERENCE_CASE_ID}"
    assert body["evidence_status"] == "partial"
    data = body["data"]
    assert data["transaction_id"] == "TXN-98765"
    assert data["customer_id"] == "CUST-1024"
    assert data["transaction_amount"] == 45000
    assert data["currency"] == "INR"
    assert data["transaction_channel"] == "online_card"
    assert data["transaction_location"] == "Mumbai"


def test_missing_transaction_fields_not_invented(client: TestClient) -> None:
    """Fields the system does not store are reported missing, not faked."""
    body = client.get(URL, auth=ALICE).json()

    missing = body["missing_fields"]
    assert "transaction_timestamp" in missing
    assert "transaction_status" in missing
    assert "merchant" in missing  # reference case has no merchant
    assert "transaction_timestamp" not in body["data"]
    assert "transaction_status" not in body["data"]


def test_nonexistent_case(client: TestClient) -> None:
    """A missing case returns 404."""
    response = client.get("/cases/BFS-FRD-9999/evidence/transaction", auth=ALICE)

    assert response.status_code == 404


def test_unauthorized_access(client: TestClient) -> None:
    """Requests without credentials are rejected with 401."""
    response = client.get(URL)

    assert response.status_code == 401


def test_cross_customer_access_prevented(client: TestClient) -> None:
    """Another customer's case cannot be read."""
    response = client.get(URL, auth=BOB)

    assert response.status_code == 403


def test_tool_failure_returns_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing evidence tool surfaces as a 500, not an empty success."""
    def _boom(db, case_id):  # noqa: ANN001, ANN202
        raise RuntimeError("synthetic tool failure")

    monkeypatch.setattr(
        transaction_service, "get_transaction_evidence", _boom
    )
    response = client.get(URL, auth=ALICE)

    assert response.status_code == 500


def test_evidence_schema_validation(client: TestClient) -> None:
    """The response body validates against the shared evidence schema."""
    body = client.get(URL, auth=ALICE).json()
    parsed = EvidenceResponse.model_validate(body)

    assert parsed.evidence_status.value in {"available", "partial", "unavailable"}
    assert isinstance(parsed.missing_fields, list)
    assert isinstance(parsed.data, dict)
