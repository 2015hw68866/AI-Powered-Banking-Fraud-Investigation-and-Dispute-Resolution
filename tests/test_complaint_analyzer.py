"""Tests for the GenAI complaint analyzer endpoints and service."""

import json
import os

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app.models.schemas import ComplaintAnalysis
from app.services import llm_client

load_dotenv()  # pick up GOOGLE_API_KEY for the optional integration test

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def test_analyze_complaint_success(client: TestClient) -> None:
    """Analysis runs end-to-end and returns validated structure."""
    response = client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE)

    assert response.status_code == 200
    body = response.json()
    assert body["case_id"] == REFERENCE_CASE_ID
    assert body["allegation_type"] == "unauthorized"
    assert body["complaint_summary"]
    assert isinstance(body["extracted_facts"], dict)
    assert isinstance(body["unknown_fields"], list)
    assert "mock_provider" in body["validation_flags"]
    assert body["model_name"] == "mock-llm"
    assert any(
        "complaint_text" in ref for ref in body["source_references"]
    )


def test_extracted_facts_propagated(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Facts returned by the model flow through into the response."""
    canned = json.dumps(
        {
            "allegation_type": "unauthorized",
            "complaint_summary": "Customer disputes an online card charge.",
            "extracted_facts": {
                "customer_location": "Bengaluru",
                "transaction_location": "Mumbai",
                "transaction_amount": 45000,
            },
            "unknown_fields": ["authentication_outcome"],
            "validation_flags": [],
        }
    )
    monkeypatch.setattr(llm_client, "generate_text", lambda prompt: canned)

    body = client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE).json()

    assert body["extracted_facts"]["customer_location"] == "Bengaluru"
    assert body["extracted_facts"]["transaction_location"] == "Mumbai"
    assert body["unknown_fields"] == ["authentication_outcome"]


def test_analysis_persisted_and_retrievable(client: TestClient) -> None:
    """POST /analyze persists; GET /analysis returns the latest run."""
    client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE)

    response = client.get(f"/cases/{REFERENCE_CASE_ID}/analysis", auth=ALICE)

    assert response.status_code == 200
    assert response.json()["case_id"] == REFERENCE_CASE_ID


def test_invalid_llm_response(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-JSON model output is a controlled 502, never silently accepted."""
    monkeypatch.setattr(
        llm_client, "generate_text", lambda prompt: "sure! fraud = true ;)"
    )
    response = client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE)

    assert response.status_code == 502


def test_llm_service_outage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Provider unavailability surfaces as 503."""
    def _down(prompt):  # noqa: ANN001, ANN202
        raise llm_client.LLMUnavailableError("provider unreachable")

    monkeypatch.setattr(llm_client, "generate_text", _down)
    response = client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE)

    assert response.status_code == 503


def test_analysis_not_found_for_unanalyzed_case(client: TestClient) -> None:
    """GET /analysis 404s when the case was never analyzed."""
    response = client.get(f"/cases/{REFERENCE_CASE_ID}/analysis", auth=ALICE)

    assert response.status_code == 404


def test_nonexistent_case(client: TestClient) -> None:
    """A missing case returns 404 for both analyze and analysis."""
    assert client.post("/cases/BFS-FRD-9999/analyze", auth=ALICE).status_code == 404
    assert client.get("/cases/BFS-FRD-9999/analysis", auth=ALICE).status_code == 404


def test_unauthorized_access(client: TestClient) -> None:
    """Requests without credentials are rejected with 401."""
    assert client.post(f"/cases/{REFERENCE_CASE_ID}/analyze").status_code == 401


def test_cross_customer_access_prevented(client: TestClient) -> None:
    """Another customer cannot analyze or read the analysis."""
    assert client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=BOB).status_code == 403
    assert client.get(f"/cases/{REFERENCE_CASE_ID}/analysis", auth=BOB).status_code == 403


def test_analysis_audit_event(client: TestClient) -> None:
    """A successful analysis is recorded in the audit log."""
    client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE)

    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE).json()
    assert any(e["event_type"] == "complaint_analyzed" for e in events)


@pytest.mark.skipif(
    not os.getenv("GOOGLE_API_KEY"),
    reason="GOOGLE_API_KEY not configured — skipping real-provider test",
)
def test_real_llm_integration(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Optional integration test against the configured real provider.

    Conftest pins LLM_PROVIDER=mock for deterministic unit tests; this
    test opts back into the real provider when a key is available.
    """
    monkeypatch.setenv("LLM_PROVIDER", "google")

    response = client.post(f"/cases/{REFERENCE_CASE_ID}/analyze", auth=ALICE)

    assert response.status_code == 200
    parsed = ComplaintAnalysis.model_validate(response.json())
    assert parsed.allegation_type.value in {
        "unauthorized", "duplicate", "suspicious"
    }
    assert parsed.model_name != "mock-llm"
