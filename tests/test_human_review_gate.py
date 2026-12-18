"""Tests for the mandatory human-review gate and analyst dispositions."""

from fastapi.testclient import TestClient

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _start(client: TestClient) -> None:
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    assert response.status_code == 200, response.text


def test_analyst_approve_route(
    client: TestClient, policy_index_dir: str
) -> None:
    """An authorized analyst disposition resumes and completes the run."""
    _start(client)
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "approve_route",
            "rationale": "Evidence reviewed and further authentication "
            "verification is required.",
        },
        auth=ANALYST,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["workflow_status"] == "completed"
    assert body["review_required"] is False

    status = client.get(f"/cases/{REFERENCE_CASE_ID}/status", auth=ADMIN).json()
    assert status["case_status"] == "closed"


def test_unauthorized_analyst_review(
    client: TestClient, policy_index_dir: str
) -> None:
    """Only analysts/admins may submit dispositions."""
    _start(client)
    payload = {"decision": "approve_route", "rationale": "reviewed carefully"}

    # Unauthenticated → 401
    assert client.post(
        f"/cases/{REFERENCE_CASE_ID}/review", json=payload
    ).status_code == 401
    # Customer role → 403
    assert client.post(
        f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=ALICE
    ).status_code == 403
    # Cross-customer analyst without assignment → 403
    assert client.post(
        f"/cases/{REFERENCE_CASE_ID}/review", json=payload, auth=BOB
    ).status_code == 403


def test_missing_review_rationale(
    client: TestClient, policy_index_dir: str
) -> None:
    """Dispositions require a rationale."""
    _start(client)

    for bad in (
        {"decision": "approve_route"},                    # missing field
        {"decision": "approve_route", "rationale": ""},   # empty
        {"decision": "approve_route", "rationale": "ok"}, # too short
    ):
        assert (
            client.post(
                f"/cases/{REFERENCE_CASE_ID}/review", json=bad, auth=ANALYST
            ).status_code
            == 422
        )


def test_gate_bypass_via_status_patch_blocked(
    client: TestClient, policy_index_dir: str
) -> None:
    """Direct status updates cannot close a case or fake the gate."""
    _start(client)

    for target in ("closed", "pending_human_review"):
        response = client.patch(
            f"/cases/{REFERENCE_CASE_ID}/status",
            json={"new_status": target},
            auth=ANALYST,
        )
        assert response.status_code == 403


def test_review_requires_pending_gate(client: TestClient) -> None:
    """Review on a case with no pending gate is rejected."""
    response = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "approve_route", "rationale": "no gate exists here"},
        auth=ANALYST,
    )
    assert response.status_code == 409


def test_escalate_re_arms_gate(
    client: TestClient, policy_index_dir: str
) -> None:
    """Escalation keeps the gate open for another analyst decision."""
    _start(client)

    first = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "escalate", "rationale": "needs senior analyst eyes"},
        auth=ANALYST,
    ).json()
    assert first["workflow_status"] == "pending_human_review"

    second = client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={"decision": "approve_route", "rationale": "senior review complete"},
        auth=ADMIN,
    ).json()
    assert second["workflow_status"] == "completed"


def test_no_automatic_refund_or_freeze(
    client: TestClient, policy_index_dir: str
) -> None:
    """Nothing in the run refunds, freezes, or verdicts."""
    _start(client)
    report = client.get(
        f"/cases/{REFERENCE_CASE_ID}/investigation/report", auth=ALICE
    ).json()

    for forbidden in ("fraud", "refund", "freeze", "verdict"):
        assert forbidden not in report
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE).json()
    assert not any("refund" in e["event_type"] for e in events)
    assert not any("freeze" in e["event_type"] for e in events)


def test_review_audit_events(
    client: TestClient, policy_index_dir: str
) -> None:
    """The analyst disposition is audited with identity + rationale."""
    _start(client)
    client.post(
        f"/cases/{REFERENCE_CASE_ID}/review",
        json={
            "decision": "approve_route",
            "rationale": "evidence reviewed thoroughly",
        },
        auth=ANALYST,
    )
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()

    review_events = [e for e in events if e["event_type"] == "review_decision"]
    assert review_events
    assert review_events[0]["actor_id"] == "analyst_neha"
    assert "analyst_neha" in review_events[0]["event_description"]
