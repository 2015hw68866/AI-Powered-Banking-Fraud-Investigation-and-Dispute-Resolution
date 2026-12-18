"""Tests for the Google ADK investigation workflow (runtime=google_adk)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database.database import SessionLocal
from app.database.models import InvestigationRun
from app.models.schemas import InvestigationReport
from app.services import device_service, llm_client
from app.workflows import google_adk_workflow

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _start(client: TestClient, auth=ALICE) -> dict:
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "google_adk"},
        auth=auth,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _session_state(case_id: str) -> dict:
    session = SessionLocal()
    try:
        run = session.execute(
            select(InvestigationRun).where(InvestigationRun.case_id == case_id)
        ).scalar_one()
        thread_id = run.thread_id
    finally:
        session.close()
    return google_adk_workflow.read_investigation_state(thread_id)


def test_successful_adk_execution(
    client: TestClient, policy_index_dir: str
) -> None:
    """The ADK pipeline reaches the human-review gate."""
    body = _start(client)

    assert body["runtime"] == "google_adk"
    assert body["workflow_status"] == "pending_human_review"
    assert body["review_required"] is True
    assert body["review_priority"] == "high"


def test_reference_case_report(
    client: TestClient, policy_index_dir: str
) -> None:
    """Normalized report carries the expected findings, no verdict."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()

    parsed = InvestigationReport.model_validate(report)
    assert parsed.runtime == "google_adk"
    assert parsed.allegation_type == "unauthorized"
    assert "location_mismatch" in parsed.observed_indicators
    assert "unrecognized_device" in parsed.observed_indicators
    assert "authentication_not_confirmed" in parsed.observed_indicators
    assert parsed.review_priority.value == "high"
    assert parsed.review_required is True
    assert parsed.recommended_route == "senior_analyst_review"
    assert "fraud" not in report


def test_coordinator_specialist_state(
    client: TestClient, policy_index_dir: str
) -> None:
    """Each specialist agent wrote its output into session state."""
    _start(client)
    state = _session_state(REFERENCE_CASE_ID)

    assert state["complaint_analysis"]["allegation_type"] == "unauthorized"
    assert state["transaction_evidence"]["evidence_id"].startswith("EVD-TXN")
    assert state["device_evidence"]["evidence_id"].startswith("EVD-DEV")
    assert state["customer_history"]["evidence_id"].startswith("EVD-HIST")
    assert state["risk_indicators"]["evidence_id"].startswith("EVD-RISK")
    assert state["policy_citations"], "expected policy citations"
    assert state["report"]["runtime"] == "google_adk"
    assert state["recommendation"] == "senior_analyst_review"
    assert state["workflow_status"] == "pending_human_review"


def test_evidence_ids_preserved(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    for expected in (
        "EVD-TXN-BFS-FRD-1001",
        "EVD-DEV-BFS-FRD-1001",
        "EVD-HIST-BFS-FRD-1001",
        "EVD-RISK-BFS-FRD-1001",
    ):
        assert expected in report["evidence_references"]


def test_policy_citations_preserved(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    assert report["policy_citations"]
    for c in report["policy_citations"]:
        assert c["document_id"].startswith("POL-")
        assert c["version"] and c["section_id"] and c["chunk_id"]


def test_missing_customer_history(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    assert "customer_history" in report["missing_evidence"]


def test_missing_policy_abstention(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setenv("POLICY_INDEX_DIR", str(tmp_path / "empty"))
    body = _start(client)
    assert body["workflow_status"] == "pending_human_review"
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    assert report["policy_citations"] == []
    assert any(m.startswith("policy:") for m in report["missing_evidence"])


def test_evidence_tool_outage_fails_safely(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(db, case_id):  # noqa: ANN001, ANN202
        raise RuntimeError("synthetic evidence outage")

    monkeypatch.setattr(device_service, "get_device_evidence", _boom)
    body = _start(client)
    assert body["workflow_status"] == "failed"
    assert "device_evidence_agent" in body["error_details"]


def test_invalid_llm_output_fails_safely(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        llm_client, "generate_text", lambda prompt: "not-json!!!"
    )
    body = _start(client)
    assert body["workflow_status"] == "failed"
    assert "complaint_intake_agent" in body["error_details"]


def test_unauthorized_investigation(client: TestClient) -> None:
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/investigate",
            json={"runtime": "google_adk"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/investigate",
            json={"runtime": "google_adk"},
            auth=BOB,
        ).status_code
        == 403
    )


def test_duplicate_investigation_prevention(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "google_adk"},
        auth=ALICE,
    )
    assert response.status_code == 409


def test_analyst_review_completes_run(
    client: TestClient, policy_index_dir: str
) -> None:
    """Same review endpoint governs the ADK runtime."""
    _start(client)
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "approve_route",
            "rationale": "Evidence reviewed; authentication verification "
            "required before dispute resolution.",
        },
        auth=ANALYST,
    )
    assert response.status_code == 200
    assert response.json()["workflow_status"] == "completed"
    status = client.get(f"/cases/{REFERENCE_CASE_ID}/status", auth=ADMIN).json()
    assert status["case_status"] == "closed"


def test_review_authorization_enforced(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    payload = {"decision": "approve_route", "rationale": "reviewed carefully"}
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ALICE
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=BOB
        ).status_code
        == 403
    )


def test_review_requires_rationale(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review",
            json={"decision": "approve_route", "rationale": "ok"},
            auth=ANALYST,
        ).status_code
        == 422
    )


def test_escalate_keeps_gate_open(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    first = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "escalate", "rationale": "needs senior review"},
        auth=ANALYST,
    ).json()
    assert first["workflow_status"] == "pending_human_review"

    second = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "approve_route", "rationale": "senior review done"},
        auth=ADMIN,
    ).json()
    assert second["workflow_status"] == "completed"


def test_gate_bypass_blocked(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    assert (
        client.patch(
            f"/cases/{REFERENCE_CASE_ID}/status",
            json={"new_status": "closed"},
            auth=ANALYST,
        ).status_code
        == 403
    )


def test_no_automatic_financial_actions(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    for forbidden in ("fraud", "refund", "freeze", "verdict"):
        assert forbidden not in report


def test_adk_audit_events(
    client: TestClient, policy_index_dir: str
) -> None:
    _start(client)
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE).json()
    types = {e["event_type"] for e in events}
    assert "investigation_started" in types
    assert "investigation_node" in types
    assert "review_gate_armed" in types
