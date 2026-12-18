"""Generate sanitized execution traces for documentation.

Runs the real workflows against an isolated temporary database with the
mock LLM provider (deterministic, no external API calls) and writes
JSON traces to ``docs/traces/``. No secrets, tokens, or credentials are
recorded — only case IDs, node/tool names, evidence IDs, policy refs,
state transitions, review status and audit event IDs.

Usage:
    python -m scripts.generate_traces
"""

import json
import os
import tempfile
from pathlib import Path

# --- Isolated environment (mirrors tests/conftest.py) ----------------------
_TMP = tempfile.mkdtemp(prefix="fintrust_traces_")
_IDX = tempfile.mkdtemp(prefix="fintrust_traces_idx_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/trace.db"
os.environ["CHECKPOINT_DB"] = f"{_TMP}/checkpoints.sqlite"
os.environ["ADK_SESSION_DB"] = f"{_TMP}/adk_sessions.db"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_PROVIDER"] = "local"
os.environ["POLICY_INDEX_DIR"] = _IDX
os.environ.setdefault("POLICIES_DIR", "data/policies")
os.environ["FINTRUST_USERS"] = json.dumps(
    [
        {"username": "cust_alice", "password": "alice-test-pass",
         "role": "customer", "customer_id": "CUST-1024"},
        {"username": "analyst_neha", "password": "analyst-test-pass",
         "role": "analyst", "assigned_cases": ["BFS-FRD-1001"]},
        {"username": "admin_root", "password": "admin-test-pass",
         "role": "admin"},
    ]
)

from fastapi.testclient import TestClient  # noqa: E402

from app.database.database import Base, engine  # noqa: E402
from app.database.seed import seed_reference_case  # noqa: E402
from app.main import app  # noqa: E402
from app.services.policy_indexer import index_policies  # noqa: E402

ALICE = ("cust_alice", "alice-test-pass")
ANALYST = ("analyst_neha", "analyst-test-pass")
ADMIN = ("admin_root", "admin-test-pass")

OUT_DIR = Path("docs/traces")

TWIN_PAYLOAD = {
    "case_id": "BFS-FRD-9001",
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
}


def _reset() -> TestClient:
    """Fresh tables + reseed; returns a test client."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed_reference_case()
    return TestClient(app)


def _audit(client: TestClient, case_id: str) -> list[dict]:
    resp = client.get(f"/cases/{case_id}/audit", auth=ADMIN)
    resp.raise_for_status()
    return resp.json()


def _write(name: str, trace: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    path.write_text(json.dumps(trace, indent=2, default=str))
    print(f"wrote {path}")


def _node_events(events: list[dict]) -> list[str]:
    """Extract the ordered node/agent names from audit descriptions."""
    nodes = []
    for e in events:
        if e["event_type"] == "investigation_node":
            nodes.append(e["event_description"].split(":")[0])
    return nodes


def trace_langgraph() -> None:
    client = _reset()
    started = client.post(
        "/cases/BFS-FRD-1001/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    report = client.get(
        "/cases/BFS-FRD-1001/investigation/report", auth=ALICE
    ).json()
    events = _audit(client, "BFS-FRD-1001")
    _write(
        "langgraph_bfs_frd_1001.json",
        {
            "trace": "langgraph_reference_case_investigation",
            "case_id": "BFS-FRD-1001",
            "runtime": "langgraph",
            "start_response": started.json(),
            "nodes_executed": _node_events(events),
            "evidence_ids": report["evidence_references"],
            "observed_indicators": report["observed_indicators"],
            "policy_citations": [
                c["source_reference"] for c in report["policy_citations"]
            ],
            "review_priority": report["review_priority"],
            "recommended_route": report["recommended_route"],
            "workflow_status": started.json()["workflow_status"],
            "review_required": True,
            "audit_events": [
                {"event_id": e["event_id"], "event_type": e["event_type"],
                 "actor_id": e["actor_id"], "timestamp": e["timestamp"]}
                for e in events
            ],
        },
    )


def trace_google_adk() -> None:
    client = _reset()
    # One investigation per case is enforced — the ADK run uses an
    # identical twin of the reference case (same synthetic fields).
    client.post("/cases", json=TWIN_PAYLOAD, auth=ADMIN)
    started = client.post(
        "/cases/BFS-FRD-9001/investigate",
        json={"runtime": "google_adk"},
        auth=ADMIN,
    )
    report = client.get(
        "/cases/BFS-FRD-9001/investigation/report", auth=ADMIN
    ).json()
    events = _audit(client, "BFS-FRD-9001")
    _write(
        "google_adk_bfs_frd_9001_twin.json",
        {
            "trace": "google_adk_reference_twin_investigation",
            "case_id": "BFS-FRD-9001",
            "note": "Twin of BFS-FRD-1001 (identical synthetic fields); "
                    "one investigation per case is enforced.",
            "runtime": "google_adk",
            "start_response": started.json(),
            "agents_executed": _node_events(events),
            "evidence_ids": report["evidence_references"],
            "observed_indicators": report["observed_indicators"],
            "policy_citations": [
                c["source_reference"] for c in report["policy_citations"]
            ],
            "review_priority": report["review_priority"],
            "recommended_route": report["recommended_route"],
            "workflow_status": started.json()["workflow_status"],
            "review_required": True,
            "audit_events": [
                {"event_id": e["event_id"], "event_type": e["event_type"],
                 "actor_id": e["actor_id"], "timestamp": e["timestamp"]}
                for e in events
            ],
        },
    )


def trace_missing_policy() -> None:
    client = _reset()
    os.environ["POLICY_INDEX_DIR"] = f"{_TMP}/empty_index"
    try:
        started = client.post(
            "/cases/BFS-FRD-1001/investigate",
            json={"runtime": "langgraph"},
            auth=ALICE,
        )
        report = client.get(
            "/cases/BFS-FRD-1001/investigation/report", auth=ALICE
        ).json()
    finally:
        os.environ["POLICY_INDEX_DIR"] = _IDX
    _write(
        "missing_policy_abstention.json",
        {
            "trace": "missing_policy_abstention",
            "case_id": "BFS-FRD-1001",
            "runtime": "langgraph",
            "scenario": "Policy index directory empty/missing — "
                        "retrieval must abstain, not fabricate.",
            "workflow_status": started.json()["workflow_status"],
            "policy_citations": report["policy_citations"],
            "missing_evidence": report["missing_evidence"],
            "abstention": report["policy_citations"] == [],
        },
    )


def trace_evidence_outage() -> None:
    client = _reset()
    from app.services import device_service

    original = device_service.get_device_evidence

    def _boom(db, case_id):  # noqa: ANN001, ANN202
        raise RuntimeError("simulated device service outage")

    device_service.get_device_evidence = _boom
    try:
        started = client.post(
            "/cases/BFS-FRD-1001/investigate",
            json={"runtime": "langgraph"},
            auth=ALICE,
        )
    finally:
        device_service.get_device_evidence = original
    events = _audit(client, "BFS-FRD-1001")
    _write(
        "evidence_outage.json",
        {
            "trace": "evidence_tool_outage",
            "case_id": "BFS-FRD-1001",
            "runtime": "langgraph",
            "scenario": "device_service.get_device_evidence raised "
                        "RuntimeError mid-run.",
            "start_response": started.json(),
            "nodes_completed_before_failure": _node_events(events),
            "workflow_status": started.json()["workflow_status"],
            "error_details": started.json()["error_details"],
            "audit_events": [
                {"event_id": e["event_id"], "event_type": e["event_type"]}
                for e in events
            ],
        },
    )


def trace_human_review_approval() -> None:
    client = _reset()
    client.post(
        "/cases/BFS-FRD-1001/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    review = client.post(
        "/cases/BFS-FRD-1001/review",
        json={
            "decision": "approve_route",
            "rationale": "Evidence reviewed; authentication verification "
            "required before dispute resolution.",
        },
        auth=ANALYST,
    )
    status = client.get("/cases/BFS-FRD-1001/status", auth=ADMIN).json()
    events = _audit(client, "BFS-FRD-1001")
    _write(
        "human_review_approval.json",
        {
            "trace": "human_review_approval",
            "case_id": "BFS-FRD-1001",
            "runtime": "langgraph",
            "review_request": {
                "decision": "approve_route",
                "rationale": "[analyst-supplied rationale, required]",
                "analyst_identity": "server-side auth context "
                "(analyst_neha) — never client-supplied",
            },
            "review_response": review.json(),
            "case_status_after": status["case_status"],
            "audit_events": [
                {"event_id": e["event_id"], "event_type": e["event_type"],
                 "actor_id": e["actor_id"], "timestamp": e["timestamp"]}
                for e in events
                if e["event_type"] in ("review_decision", "status_changed")
            ],
        },
    )


def trace_unauthorized_review_rejection() -> None:
    client = _reset()
    client.post(
        "/cases/BFS-FRD-1001/investigate",
        json={"runtime": "langgraph"},
        auth=ALICE,
    )
    denied = client.post(
        "/cases/BFS-FRD-1001/review",
        json={"decision": "approve_route", "rationale": "customer cannot"},
        auth=ALICE,  # customer role — must be rejected
    )
    status = client.get("/cases/BFS-FRD-1001/status", auth=ADMIN).json()
    _write(
        "unauthorized_review_rejection.json",
        {
            "trace": "unauthorized_review_rejection",
            "case_id": "BFS-FRD-1001",
            "scenario": "Customer role attempted a review disposition.",
            "response_status_code": denied.status_code,
            "response_body": denied.json(),
            "case_status_after": status["case_status"],
            "gate_still_armed": status["case_status"]
            == "pending_human_review",
        },
    )


def main() -> None:
    index_policies(policies_dir="data/policies", persist_dir=_IDX)
    trace_langgraph()
    trace_google_adk()
    trace_missing_policy()
    trace_evidence_outage()
    trace_human_review_approval()
    trace_unauthorized_review_rejection()


if __name__ == "__main__":
    main()
