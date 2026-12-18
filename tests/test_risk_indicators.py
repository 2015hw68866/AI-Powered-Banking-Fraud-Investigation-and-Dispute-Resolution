"""Tests for the risk indicator analysis endpoint and tool."""

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import RiskAnalysisResponse
from app.services import device_service

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"
URL = f"/cases/{REFERENCE_CASE_ID}/evidence/risk"


def _indicator_names(body: dict) -> set[str]:
    return {i["name"] for i in body["indicators"]}


def test_location_mismatch_indicator(client: TestClient) -> None:
    """Bengaluru vs Mumbai surfaces a location mismatch indicator."""
    body = client.get(URL, auth=ALICE).json()

    assert "location_mismatch" in _indicator_names(body)


def test_unrecognized_device_indicator(client: TestClient) -> None:
    """An unrecognized device is flagged as an indicator."""
    body = client.get(URL, auth=ALICE).json()

    assert "unrecognized_device" in _indicator_names(body)


def test_unconfirmed_authentication_indicator(client: TestClient) -> None:
    """Unconfirmed authentication is flagged as an indicator."""
    body = client.get(URL, auth=ALICE).json()

    assert "authentication_not_confirmed" in _indicator_names(body)


def test_indicators_reference_evidence_ids(client: TestClient) -> None:
    """Every indicator cites the evidence IDs that support it."""
    body = client.get(URL, auth=ALICE).json()

    for indicator in body["indicators"]:
        assert indicator["evidence_ids"], indicator
        assert all(eid.startswith("EVD-") for eid in indicator["evidence_ids"])


def test_review_priority_is_triage_not_verdict(client: TestClient) -> None:
    """Priority is suggested triage — there is no fraud verdict."""
    body = client.get(URL, auth=ALICE).json()

    assert body["review_priority"] == "high"
    assert "fraud" not in body
    assert "fraud" not in body["data"]


def test_missing_evidence_reported(client: TestClient) -> None:
    """Missing inputs (e.g. customer history) are surfaced."""
    body = client.get(URL, auth=ALICE).json()

    assert "customer_history" in body["missing_evidence"]


def test_nonexistent_case(client: TestClient) -> None:
    """A missing case returns 404."""
    response = client.get("/cases/BFS-FRD-9999/evidence/risk", auth=ALICE)

    assert response.status_code == 404


def test_unauthorized_access(client: TestClient) -> None:
    """Requests without credentials are rejected with 401."""
    assert client.get(URL).status_code == 401


def test_cross_customer_access_prevented(client: TestClient) -> None:
    """Another customer's case cannot be analyzed."""
    assert client.get(URL, auth=BOB).status_code == 403


def test_tool_failure_returns_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing inner tool surfaces as a 500, not an empty success."""
    def _boom(db, case_id):  # noqa: ANN001, ANN202
        raise RuntimeError("synthetic device tool failure")

    monkeypatch.setattr(device_service, "get_device_evidence", _boom)
    response = client.get(URL, auth=ALICE)

    assert response.status_code == 500


def test_evidence_schema_validation(client: TestClient) -> None:
    """The response validates against the risk analysis schema."""
    parsed = RiskAnalysisResponse.model_validate(
        client.get(URL, auth=ALICE).json()
    )
    assert parsed.review_priority.value == "high"
    assert len(parsed.indicators) == 3
    assert parsed.contradictions == []
