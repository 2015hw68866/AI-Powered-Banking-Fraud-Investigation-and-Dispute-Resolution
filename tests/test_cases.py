"""Tests for the fraud complaint case management APIs.

Runs against an isolated SQLite database seeded with the synthetic
reference case BFS-FRD-1001 (owned by CUST-1024 / user cust_alice).
"""

from fastapi.testclient import TestClient

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"


def _valid_payload(**overrides: object) -> dict:
    """Build a valid complaint payload; caller may override any field."""
    payload = {
        "customer_id": "CUST-2048",
        "transaction_id": "TXN-55555",
        "complaint_text": "I did not make this purchase (synthetic).",
        "allegation_type": "unauthorized",
        "transaction_amount": 1250.50,
        "currency": "INR",
        "transaction_channel": "online_card",
        "merchant": "SynthMart",
        "customer_location": "Pune",
        "transaction_location": "Delhi",
        "device_recognized": False,
        "authentication_status": "unknown",
    }
    payload.update(overrides)
    return payload


def test_submit_complaint_success(client: TestClient) -> None:
    """A customer can register a complaint and gets an auto case ID."""
    response = client.post("/cases", json=_valid_payload(), auth=BOB)

    assert response.status_code == 201
    body = response.json()
    assert body["case_id"].startswith("BFS-FRD-")
    assert body["case_id"] != REFERENCE_CASE_ID
    assert body["case_status"] == "submitted"
    assert body["customer_id"] == "CUST-2048"


def test_missing_customer_id(client: TestClient) -> None:
    """Missing customer_id fails request validation."""
    payload = _valid_payload()
    del payload["customer_id"]

    response = client.post("/cases", json=payload, auth=BOB)

    assert response.status_code == 422


def test_empty_complaint_text(client: TestClient) -> None:
    """Whitespace-only complaint text is rejected."""
    response = client.post(
        "/cases", json=_valid_payload(complaint_text="   "), auth=BOB
    )

    assert response.status_code == 422


def test_negative_transaction_amount(client: TestClient) -> None:
    """A non-positive transaction amount fails validation."""
    response = client.post(
        "/cases", json=_valid_payload(transaction_amount=-100), auth=BOB
    )

    assert response.status_code == 422


def test_invalid_allegation_type(client: TestClient) -> None:
    """An allegation type outside the allowed enum is rejected."""
    response = client.post(
        "/cases", json=_valid_payload(allegation_type="card_fraud"), auth=BOB
    )

    assert response.status_code == 422


def test_get_existing_case(client: TestClient) -> None:
    """The owning customer can retrieve the seeded reference case."""
    response = client.get(f"/cases/{REFERENCE_CASE_ID}", auth=ALICE)

    assert response.status_code == 200
    body = response.json()
    assert body["case_id"] == REFERENCE_CASE_ID
    assert body["customer_id"] == "CUST-1024"
    assert body["transaction_id"] == "TXN-98765"
    assert body["transaction_amount"] == 45000
    assert body["currency"] == "INR"


def test_get_nonexistent_case(client: TestClient) -> None:
    """A missing case returns 404 even for an admin."""
    response = client.get("/cases/BFS-FRD-9999", auth=ADMIN)

    assert response.status_code == 404


def test_get_case_status(client: TestClient) -> None:
    """The status endpoint reports the investigation status."""
    response = client.get(f"/cases/{REFERENCE_CASE_ID}/status", auth=ALICE)

    assert response.status_code == 200
    body = response.json()
    assert body["case_id"] == REFERENCE_CASE_ID
    assert body["case_status"] == "submitted"


def test_get_audit_history(client: TestClient) -> None:
    """Audit history contains the case creation event."""
    response = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE)

    assert response.status_code == 200
    events = response.json()
    assert len(events) >= 1
    assert any(event["event_type"] == "case_created" for event in events)
    assert all(event["case_id"] == REFERENCE_CASE_ID for event in events)


def test_unauthorized_access(client: TestClient) -> None:
    """Requests without credentials or with bad passwords are rejected."""
    assert client.get(f"/cases/{REFERENCE_CASE_ID}").status_code == 401
    assert (
        client.get(
            f"/cases/{REFERENCE_CASE_ID}", auth=("cust_alice", "wrong-pass")
        ).status_code
        == 401
    )
    assert client.post("/cases", json=_valid_payload()).status_code == 401


def test_cross_customer_access_prevented(client: TestClient) -> None:
    """A customer cannot read another customer's case."""
    response = client.get(f"/cases/{REFERENCE_CASE_ID}", auth=BOB)

    assert response.status_code == 403

    # Cross-customer status and audit reads are also denied.
    assert client.get(f"/cases/{REFERENCE_CASE_ID}/status", auth=BOB).status_code == 403
    assert client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=BOB).status_code == 403


def test_duplicate_case_id_conflict(client: TestClient) -> None:
    """Submitting an explicit duplicate case_id returns 409."""
    response = client.post(
        "/cases",
        json=_valid_payload(case_id=REFERENCE_CASE_ID),
        auth=ADMIN,
    )

    assert response.status_code == 409


def test_analyst_status_transition_and_customer_denied(client: TestClient) -> None:
    """Only authorized roles can change case status; change is audited."""
    response = client.patch(
        f"/cases/{REFERENCE_CASE_ID}/status",
        json={"new_status": "investigating", "reason": "Assigned for review"},
        auth=ANALYST,
    )
    assert response.status_code == 200
    assert response.json()["case_status"] == "investigating"

    # A customer may not change case status.
    denied = client.patch(
        f"/cases/{REFERENCE_CASE_ID}/status",
        json={"new_status": "closed"},
        auth=ALICE,
    )
    assert denied.status_code == 403

    # The transition was recorded in the append-only audit log.
    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ADMIN).json()
    assert any(
        event["event_type"] == "status_changed"
        and "investigating" in event["event_description"]
        for event in events
    )
