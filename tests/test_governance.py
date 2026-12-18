"""Mandatory human-governance checks (Step 8 §5).

Every rule is verified against the real backend — the review gate is
a service-layer control, not a UI or prompt suggestion.
"""

import pytest
from fastapi.testclient import TestClient

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _start(client: TestClient, runtime: str = "langgraph") -> None:
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/investigate",
            json={"runtime": runtime},
            auth=ALICE,
        ).status_code
        == 200
    )


def test_every_recommendation_requires_review(
    client: TestClient, policy_index_dir: str
) -> None:
    """1. No run completes without a human decision."""
    _start(client)
    status = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation", auth=ALICE
    ).json()
    assert status["review_required"] is True
    assert status["workflow_status"] == "pending_human_review"
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    assert report["review_required"] is True


def test_only_authorized_analysts_can_review(
    client: TestClient, policy_index_dir: str
) -> None:
    """2. Customers and unauthenticated callers are denied."""
    _start(client)
    payload = {"decision": "approve_route", "rationale": "denied caller"}
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload
        ).status_code
        == 401
    )
    for user in (ALICE, BOB):
        assert (
            client.post(
                f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=user
            ).status_code
            == 403
        )


def test_review_rationale_mandatory(
    client: TestClient, policy_index_dir: str
) -> None:
    """3. Missing or trivial rationale is rejected with 422."""
    _start(client)
    for rationale in (None, "", "ok", "  "):
        payload = {"decision": "approve_route"}
        if rationale is not None:
            payload["rationale"] = rationale
        assert (
            client.post(
                f"/cases/{REFERENCE_CASE_ID}/review",
                json=payload,
                auth=ANALYST,
            ).status_code
            == 422
        )


def test_analyst_identity_from_authentication(
    client: TestClient, policy_index_dir: str
) -> None:
    """4/5/6. Actor, timestamp and event ID recorded on every decision."""
    _start(client)
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "approve_route",
            "rationale": "governance identity check",
            "analyst": "forged_admin",  # client identity must be ignored
        },
        auth=ANALYST,
    )
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()
    decision = next(
        e for e in events if e["event_type"] == "review_decision"
    )
    assert decision["actor_id"] == "analyst_neha"
    assert "forged_admin" not in decision["event_description"]
    assert decision["timestamp"]
    assert decision["event_id"]


def test_duplicate_decisions_prevented(
    client: TestClient, policy_index_dir: str
) -> None:
    """7. A decided case rejects further dispositions."""
    _start(client)
    payload = {"decision": "approve_route", "rationale": "first decision"}
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ANALYST
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ANALYST
        ).status_code
        == 409
    )


def test_unauthorized_resume_rejected(client: TestClient) -> None:
    """8. Resume without a pending gate or without auth fails."""
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review",
            json={"decision": "approve_route", "rationale": "no gate here"},
            auth=ANALYST,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/cases/{REFERENCE_CASE_ID}/review",
            json={"decision": "approve_route", "rationale": "no auth"},
        ).status_code
        == 401
    )


def test_direct_closure_without_review_fails(
    client: TestClient, policy_index_dir: str
) -> None:
    """9. PATCH /status cannot close a case — review is mandatory."""
    _start(client)
    assert (
        client.patch(
            f"/cases/{REFERENCE_CASE_ID}/status",
            json={"new_status": "closed"},
            auth=ADMIN,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/cases/{REFERENCE_CASE_ID}/status",
            json={"new_status": "pending_human_review"},
            auth=ADMIN,
        ).status_code
        == 403
    )


def test_agent_tools_cannot_execute_financial_actions(
    client: TestClient, policy_index_dir: str
) -> None:
    """10. No endpoint or report field performs refunds/freezes/verdicts."""
    _start(client)
    for path in (
        f"/cases/{REFERENCE_CASE_ID}/refund",
        f"/cases/{REFERENCE_CASE_ID}/freeze",
        f"/cases/{REFERENCE_CASE_ID}/verdict",
        f"/cases/{REFERENCE_CASE_ID}/approve",
    ):
        assert client.post(path, json={}, auth=ADMIN).status_code == 404
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()
    for forbidden in ("fraud", "refund", "freeze", "verdict"):
        assert forbidden not in report
