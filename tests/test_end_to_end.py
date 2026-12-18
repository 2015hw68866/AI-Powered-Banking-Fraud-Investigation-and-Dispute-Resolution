"""End-to-end workflow tests — full lifecycle on each runtime.

Complaint submission -> validation -> persistence -> GenAI extraction
-> evidence tools -> risk analysis -> policy RAG -> recommendation ->
mandatory human review -> analyst decision -> audit verification.

Each runtime uses its own case so reports never overwrite each other.
"""

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import InvestigationReport

ALICE = ("cust_alice", "alice-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

CASE_BY_RUNTIME = {
    "langgraph": "BFS-FRD-8001",
    "google_adk": "BFS-FRD-8002",
}

COMPLAINT = {
    "customer_id": "CUST-1024",
    "transaction_id": "TXN-99801",
    "complaint_text": (
        "I did not authorize this online card transaction. "
        "I was in Bengaluru, but the transaction appears "
        "to have originated from Mumbai."
    ),
    "allegation_type": "unauthorized",
    "transaction_amount": 45000.0,
    "currency": "INR",
    "transaction_channel": "online_card",
    "merchant": None,
    "customer_location": "Bengaluru",
    "transaction_location": "Mumbai",
    "device_recognized": False,
    "authentication_status": "not_confirmed",
}


@pytest.mark.parametrize("runtime", ["langgraph", "google_adk"])
def test_full_workflow_end_to_end(
    client: TestClient, policy_index_dir: str, runtime: str
) -> None:
    """The entire pipeline works on both runtimes, end to end."""
    case_id = CASE_BY_RUNTIME[runtime]

    # 1-3. Complaint submission -> validation -> persistence
    create = client.post(
        "/cases", json={**COMPLAINT, "case_id": case_id}, auth=ADMIN
    )
    assert create.status_code == 201, create.text
    persisted = client.get(f"/cases/{case_id}", auth=ADMIN).json()
    assert persisted["customer_id"] == "CUST-1024"
    assert persisted["case_status"] == "submitted"

    # 4-8. GenAI extraction, evidence tools, risk, policy RAG, report —
    # all inside the investigation run.
    start = client.post(
        f"/cases/{case_id}/investigate",
        json={"runtime": runtime},
        auth=ALICE,
    )
    assert start.status_code == 200, start.text
    assert start.json()["runtime"] == runtime
    assert start.json()["workflow_status"] == "pending_human_review"

    report_resp = client.get(
        f"/cases/{case_id}/investigation/report", auth=ADMIN
    )
    assert report_resp.status_code == 200
    report = InvestigationReport.model_validate(report_resp.json())
    assert report.runtime == runtime
    assert report.allegation_type == "unauthorized"          # GenAI
    assert len(report.evidence_references) == 4              # evidence IDs
    assert "location_mismatch" in report.observed_indicators  # risk
    assert "unrecognized_device" in report.observed_indicators
    assert "authentication_not_confirmed" in report.observed_indicators
    assert report.policy_citations                            # policy RAG
    assert report.recommended_route == "senior_analyst_review"
    assert report.review_required is True                     # no verdict

    # 9. Mandatory human review — case is gated, cannot close directly
    status = client.get(f"/cases/{case_id}/status", auth=ADMIN).json()
    assert status["case_status"] == "pending_human_review"
    assert (
        client.patch(
            f"/cases/{case_id}/status",
            json={"new_status": "closed"},
            auth=ADMIN,
        ).status_code
        == 403
    )

    # 10. Analyst routing decision
    review = client.post(
        f"/cases/{case_id}/review",
        json={
            "decision": "approve_route",
            "rationale": "End-to-end verification: evidence reviewed and "
            "route approved.",
        },
        auth=ADMIN,
    )
    assert review.status_code == 200
    assert review.json()["workflow_status"] == "completed"
    status = client.get(f"/cases/{case_id}/status", auth=ADMIN).json()
    assert status["case_status"] == "closed"

    # 11. Audit history — full lifecycle recorded, append-only
    events = client.get(f"/cases/{case_id}/audit", auth=ADMIN).json()
    types = [e["event_type"] for e in events]
    for expected in (
        "case_created",
        "investigation_started",
        "investigation_node",
        "review_gate_armed",
        "review_decision",
        "status_changed",
    ):
        assert expected in types, expected
    started = next(
        e for e in events if e["event_type"] == "investigation_started"
    )
    assert runtime in started["event_description"]
    assert all(e["actor_id"] for e in events)


@pytest.mark.parametrize("runtime", ["langgraph", "google_adk"])
def test_customer_cannot_close_case(
    client: TestClient, policy_index_dir: str, runtime: str
) -> None:
    """Customers can start an investigation but never dispose it."""
    case_id = f"{CASE_BY_RUNTIME[runtime]}X"
    create = client.post(
        "/cases",
        json={**COMPLAINT, "case_id": case_id},
        auth=ADMIN,
    )
    assert create.status_code == 201
    client.post(
        f"/cases/{case_id}/investigate",
        json={"runtime": runtime},
        auth=ALICE,
    )
    assert (
        client.post(
            f"/cases/{case_id}/review",
            json={"decision": "approve_route", "rationale": "not my job"},
            auth=ALICE,
        ).status_code
        == 403
    )
