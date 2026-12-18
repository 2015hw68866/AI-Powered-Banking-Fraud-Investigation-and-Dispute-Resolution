"""Tests for the review-queue endpoint and report display data."""

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import InvestigationReport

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


def test_pending_review_queue_retrieval(
    client: TestClient, policy_index_dir: str
) -> None:
    """Investigated cases appear in the queue with all display fields."""
    _start(client)
    response = client.get("/cases/review-queue", auth=ANALYST)

    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    item = items[0]
    assert item["case_id"] == REFERENCE_CASE_ID
    assert item["customer_id"] == "CUST-1024"
    assert item["allegation_type"] == "unauthorized"
    assert item["transaction_amount"] == 45000.0
    assert item["currency"] == "INR"
    assert item["runtime"] == "langgraph"
    assert item["review_priority"] == "high"
    assert item["recommended_route"] == "senior_analyst_review"
    assert item["case_status"] == "pending_human_review"


def test_queue_requires_analyst_or_admin(
    client: TestClient, policy_index_dir: str
) -> None:
    """Customers and the unauthenticated cannot see the queue."""
    _start(client)
    assert client.get("/cases/review-queue").status_code == 401
    assert (
        client.get("/cases/review-queue", auth=ALICE).status_code == 403
    )
    assert (
        client.get("/cases/review-queue", auth=BOB).status_code == 403
    )


def test_queue_scoped_to_assigned_cases(
    client: TestClient, policy_index_dir: str
) -> None:
    """Analysts only see assigned cases; admins see all."""
    _start(client)
    # analyst_neha is assigned BFS-FRD-1001 only
    items = client.get("/cases/review-queue", auth=ANALYST).json()
    assert all(i["case_id"] in {"BFS-FRD-1001"} for i in items)
    admin_items = client.get("/cases/review-queue", auth=ADMIN).json()
    assert len(admin_items) >= len(items)


def test_langgraph_report_display_fields(
    client: TestClient, policy_index_dir: str
) -> None:
    """The LangGraph report exposes everything the report view needs."""
    _start(client, "langgraph")
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ANALYST
    ).json()

    for field in (
        "complaint_summary",
        "observed_indicators",
        "contradictions",
        "missing_evidence",
        "policy_citations",
        "evidence_references",
        "recommended_route",
        "review_priority",
    ):
        assert field in report, field
    InvestigationReport.model_validate(report)


def test_google_adk_report_display_fields(
    client: TestClient, policy_index_dir: str
) -> None:
    """The Google ADK report exposes identical display fields."""
    _start(client, "google_adk")
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ANALYST
    ).json()

    parsed = InvestigationReport.model_validate(report)
    assert parsed.runtime == "google_adk"
    for field in (
        "complaint_summary",
        "observed_indicators",
        "missing_evidence",
        "policy_citations",
        "evidence_references",
        "recommended_route",
    ):
        assert field in report, field


def test_no_automatic_financial_actions(
    client: TestClient, policy_index_dir: str
) -> None:
    """Reports contain no refund/freeze/verdict fields."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ANALYST
    ).json()
    for forbidden in ("fraud", "refund", "freeze", "verdict"):
        assert forbidden not in report
