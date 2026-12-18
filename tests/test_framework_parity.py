"""Framework parity tests: LangGraph vs Google ADK.

The same synthetic case data is investigated by both runtimes; the
normalized reports must be semantically equivalent (identical fields
except case-scoped ids and free text). ``BFS-FRD-1001`` runs on
LangGraph; a twin case ``BFS-FRD-9001`` runs on Google ADK — one run
per case is enforced by design, so twins are used for comparison.
"""

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import InvestigationReport

ALICE = ("cust_alice", "alice-test-pass")
ADMIN = ("admin_root", "admin-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")

LANGGRAPH_CASE = "BFS-FRD-1001"
ADK_CASE = "BFS-FRD-9001"


def _create_twin_case(client: TestClient) -> None:
    """Create an ADK twin of the reference case (same data, new ID)."""
    response = client.post(
        "/cases",
        json={
            "case_id": ADK_CASE,
            "customer_id": "CUST-1024",
            "transaction_id": "TXN-98765",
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
        },
        auth=ADMIN,
    )
    assert response.status_code == 201, response.text


def _investigate(client: TestClient, case_id: str, runtime: str) -> dict:
    response = client.post(
        f"/cases/{case_id}/investigate",
        json={"runtime": runtime},
        auth=ADMIN,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _report(client: TestClient, case_id: str) -> dict:
    response = client.get(
        f"/cases/{case_id}/investigation/report", auth=ADMIN
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def both_reports(
    client: TestClient, policy_index_dir: str
) -> tuple[dict, dict]:
    """Run the twin cases through each runtime; return both reports."""
    _investigate(client, LANGGRAPH_CASE, "langgraph")
    _create_twin_case(client)
    _investigate(client, ADK_CASE, "google_adk")
    return (
        _report(client, LANGGRAPH_CASE),
        _report(client, ADK_CASE),
    )


def test_reports_validate_against_shared_schema(
    both_reports: tuple[dict, dict],
) -> None:
    for report in both_reports:
        parsed = InvestigationReport.model_validate(report)
        assert parsed.review_required is True


def test_case_ids_and_runtimes(both_reports: tuple[dict, dict]) -> None:
    langgraph_report, adk_report = both_reports
    assert langgraph_report["case_id"] == LANGGRAPH_CASE
    assert langgraph_report["runtime"] == "langgraph"
    assert adk_report["case_id"] == ADK_CASE
    assert adk_report["runtime"] == "google_adk"


def test_allegation_type_parity(both_reports: tuple[dict, dict]) -> None:
    langgraph_report, adk_report = both_reports
    assert langgraph_report["allegation_type"] == "unauthorized"
    assert (
        adk_report["allegation_type"] == langgraph_report["allegation_type"]
    )


def test_evidence_ids_parity(both_reports: tuple[dict, dict]) -> None:
    """Same evidence ids modulo the case suffix."""
    langgraph_report, adk_report = both_reports
    lang_ids = sorted(
        r.replace(LANGGRAPH_CASE, "{CASE}")
        for r in langgraph_report["evidence_references"]
    )
    adk_ids = sorted(
        r.replace(ADK_CASE, "{CASE}")
        for r in adk_report["evidence_references"]
    )
    assert lang_ids == adk_ids


def test_observed_indicators_parity(both_reports: tuple[dict, dict]) -> None:
    langgraph_report, adk_report = both_reports
    assert sorted(langgraph_report["observed_indicators"]) == sorted(
        adk_report["observed_indicators"]
    )


def test_missing_evidence_parity(both_reports: tuple[dict, dict]) -> None:
    langgraph_report, adk_report = both_reports
    assert sorted(langgraph_report["missing_evidence"]) == sorted(
        adk_report["missing_evidence"]
    )


def test_policy_citations_parity(both_reports: tuple[dict, dict]) -> None:
    """Both runtimes cite the same doc/version/section/chunk set."""
    langgraph_report, adk_report = both_reports

    def _key(c: dict) -> tuple:
        return (
            c["document_id"], c["version"], c["section_id"], c["chunk_id"]
        )

    assert sorted(_key(c) for c in langgraph_report["policy_citations"]) == sorted(
        _key(c) for c in adk_report["policy_citations"]
    )


def test_review_priority_and_route_parity(
    both_reports: tuple[dict, dict],
) -> None:
    langgraph_report, adk_report = both_reports
    assert langgraph_report["review_priority"] == "high"
    assert (
        adk_report["review_priority"] == langgraph_report["review_priority"]
    )
    assert adk_report["recommended_route"] == (
        langgraph_report["recommended_route"]
    )


def test_human_review_required_parity(
    both_reports: tuple[dict, dict],
) -> None:
    for report in both_reports:
        assert report["review_required"] is True
        assert report["workflow_status"] == "awaiting_human_review"


def test_both_gate_at_pending_human_review(
    client: TestClient, policy_index_dir: str
) -> None:
    """Status endpoint agrees: both runs await human review."""
    lg = _investigate(client, LANGGRAPH_CASE, "langgraph")
    _create_twin_case(client)
    adk = _investigate(client, ADK_CASE, "google_adk")

    assert lg["workflow_status"] == "pending_human_review"
    assert adk["workflow_status"] == "pending_human_review"
    assert lg["review_required"] is True and adk["review_required"] is True


def test_no_financial_actions_either_runtime(
    both_reports: tuple[dict, dict],
) -> None:
    for report in both_reports:
        for forbidden in ("fraud", "refund", "freeze", "verdict"):
            assert forbidden not in report


def test_unauthorized_rejected_both_runtimes(client: TestClient) -> None:
    for runtime in ("langgraph", "google_adk"):
        assert (
            client.post(
                f"/cases/{LANGGRAPH_CASE}/investigate",
                json={"runtime": runtime},
            ).status_code
            == 401
        )


def test_review_authority_parity(
    client: TestClient, policy_index_dir: str
) -> None:
    """Both runtimes accept the same authorized analyst disposition."""
    _investigate(client, LANGGRAPH_CASE, "langgraph")
    _create_twin_case(client)
    _investigate(client, ADK_CASE, "google_adk")

    payload = {
        "decision": "approve_route",
        "rationale": "Evidence reviewed; authentication verification "
        "required before dispute resolution.",
    }
    for case_id, analyst in ((LANGGRAPH_CASE, ANALYST), (ADK_CASE, ADMIN)):
        response = client.post(
            f"/cases/{case_id}/review", json=payload, auth=analyst
        )
        assert response.status_code == 200
        assert response.json()["workflow_status"] == "completed"


def test_error_handling_parity_evidence_outage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both runtimes fail safely — never guess — on evidence outage."""
    from app.services import device_service

    def _boom(db, case_id):  # noqa: ANN001, ANN202
        raise RuntimeError("synthetic evidence outage")

    monkeypatch.setattr(device_service, "get_device_evidence", _boom)
    _create_twin_case(client)

    lg = _investigate(client, LANGGRAPH_CASE, "langgraph")
    adk = _investigate(client, ADK_CASE, "google_adk")

    assert lg["workflow_status"] == "failed"
    assert adk["workflow_status"] == "failed"
    assert "device_evidence" in lg["error_details"]
    assert "device_evidence" in adk["error_details"]


def test_error_handling_parity_invalid_llm(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both runtimes fail safely on invalid model output."""
    from app.services import llm_client

    monkeypatch.setattr(
        llm_client, "generate_text", lambda prompt: "not-json!!!"
    )
    _create_twin_case(client)

    lg = _investigate(client, LANGGRAPH_CASE, "langgraph")
    adk = _investigate(client, ADK_CASE, "google_adk")

    assert lg["workflow_status"] == "failed"
    assert adk["workflow_status"] == "failed"
    assert "complaint_intake" in lg["error_details"]
    assert "complaint_intake" in adk["error_details"]


def test_policy_abstention_parity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Both runtimes abstain (not fail) when no policy is retrievable."""
    monkeypatch.setenv("POLICY_INDEX_DIR", str(tmp_path / "empty"))
    _create_twin_case(client)

    lg = _investigate(client, LANGGRAPH_CASE, "langgraph")
    adk = _investigate(client, ADK_CASE, "google_adk")

    for status in (lg, adk):
        assert status["workflow_status"] == "pending_human_review"

    for case_id in (LANGGRAPH_CASE, ADK_CASE):
        report = _report(client, case_id)
        assert report["policy_citations"] == []
        assert any(
            m.startswith("policy:") for m in report["missing_evidence"]
        )
