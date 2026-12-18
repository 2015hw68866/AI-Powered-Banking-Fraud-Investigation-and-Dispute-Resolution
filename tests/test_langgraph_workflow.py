"""Tests for the LangGraph investigation workflow internals."""

import pytest
from fastapi.testclient import TestClient

from app.services import device_service, llm_client
from app.workflows import langgraph_workflow

ALICE = ("cust_alice", "alice-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _start(client: TestClient, auth=ALICE) -> dict:
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=auth,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_successful_workflow_execution(
    client: TestClient, policy_index_dir: str
) -> None:
    """A run reaches the human-review gate and pauses."""
    body = _start(client)

    assert body["runtime"] == "langgraph"
    assert body["workflow_status"] == "pending_human_review"
    assert body["review_required"] is True
    assert body["review_priority"] == "high"


def test_reference_case_report_contents(
    client: TestClient, policy_index_dir: str
) -> None:
    """The normalized report has the expected findings — no verdict."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()

    assert report["runtime"] == "langgraph"
    assert report["allegation_type"] == "unauthorized"
    assert "location_mismatch" in report["observed_indicators"]
    assert "unrecognized_device" in report["observed_indicators"]
    assert "authentication_not_confirmed" in report["observed_indicators"]
    assert report["review_priority"] == "high"
    assert report["review_required"] is True
    assert report["workflow_status"] == "awaiting_human_review"
    assert "fraud" not in report


def test_evidence_ids_preserved(
    client: TestClient, policy_index_dir: str
) -> None:
    """All four evidence IDs land in the report's references."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()

    refs = report["evidence_references"]
    for expected in (
        f"EVD-TXN-{REFERENCE_CASE_ID}",
        f"EVD-DEV-{REFERENCE_CASE_ID}",
        f"EVD-HIST-{REFERENCE_CASE_ID}",
        f"EVD-RISK-{REFERENCE_CASE_ID}",
    ):
        assert expected in refs


def test_policy_citations_preserved(
    client: TestClient, policy_index_dir: str
) -> None:
    """Policy citations carry doc/version/section/chunk metadata."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()

    citations = report["policy_citations"]
    assert citations, "expected at least one policy citation"
    for c in citations:
        assert c["document_id"].startswith("POL-")
        assert c["version"]
        assert c["section_id"]
        assert c["chunk_id"]


def test_missing_customer_history(client: TestClient, policy_index_dir: str) -> None:
    """Unavailable history is surfaced, never invented."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()

    assert "customer_history" in report["missing_evidence"]


def test_missing_policy_abstention(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """With an empty policy index the workflow abstains, not fails."""
    monkeypatch.setenv("POLICY_INDEX_DIR", str(tmp_path / "nope"))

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
    """A failing evidence tool fails the run — it never guesses."""
    def _boom(db, case_id):  # noqa: ANN001, ANN202
        raise RuntimeError("synthetic evidence outage")

    monkeypatch.setattr(device_service, "get_device_evidence", _boom)
    body = _start(client)

    assert body["workflow_status"] == "failed"
    assert "device_evidence" in body["error_details"]


def test_invalid_llm_output_fails_safely(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invalid model output fails the run instead of being accepted."""
    monkeypatch.setattr(
        llm_client, "generate_text", lambda prompt: "not-json!!!"
    )
    body = _start(client)

    assert body["workflow_status"] == "failed"
    assert "complaint_intake" in body["error_details"]


def test_checkpoint_recovery(
    client: TestClient, policy_index_dir: str
) -> None:
    """A fresh checkpointer+graph instance sees the paused state —
    simulating recovery after an application restart."""
    _start(client)
    run_status = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation", auth=ALICE
    ).json()
    assert run_status["workflow_status"] == "pending_human_review"

    # Simulate restart: drop the in-process checkpointer instance and
    # rebuild against the same on-disk checkpoint file.
    langgraph_workflow._checkpointer = None
    graph = langgraph_workflow.build_graph(
        checkpointer=langgraph_workflow.get_checkpointer()
    )
    from app.database.database import SessionLocal
    from app.database.models import InvestigationRun
    from sqlalchemy import select

    session = SessionLocal()
    try:
        run = session.execute(
            select(InvestigationRun).where(
                InvestigationRun.case_id == REFERENCE_CASE_ID
            )
        ).scalar_one()
    finally:
        session.close()

    snapshot = graph.get_state({"configurable": {"thread_id": run.thread_id}})

    assert snapshot.next, "expected the run to still be gated"
    assert snapshot.values["case_id"] == REFERENCE_CASE_ID


def test_audit_event_ids_accumulate(
    client: TestClient, policy_index_dir: str
) -> None:
    """Each node appends audit event ids to the workflow state."""
    body = _start(client)

    assert len(body["audit_event_ids"]) >= 5
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE).json()
    types = {e["event_type"] for e in events}
    assert "investigation_started" in types
    assert "investigation_node" in types
