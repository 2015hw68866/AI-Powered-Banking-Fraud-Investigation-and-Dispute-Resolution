"""Tests for the policy RAG retrieval endpoint and service."""

import pytest
from fastapi.testclient import TestClient

import app.services.policy_rag as policy_rag
from app.services.embeddings import EmbeddingUnavailableError
from app.services.policy_indexer import COLLECTION_NAME

ALICE = ("cust_alice", "alice-test-pass")
BOB = ("cust_bob", "bob-test-pass")

REFERENCE_CASE_ID = "BFS-FRD-1001"
URL = f"/cases/{REFERENCE_CASE_ID}/policies/search"


def test_relevant_policy_retrieval(
    client: TestClient, policy_index_dir: str
) -> None:
    """A relevant query returns cited policy passages."""
    response = client.post(
        URL, json={"query": "unauthorized card transaction"}, auth=ALICE
    )

    assert response.status_code == 200
    body = response.json()
    assert body["abstained"] is False
    assert len(body["results"]) >= 1


def test_policy_citation_metadata(
    client: TestClient, policy_index_dir: str
) -> None:
    """Each passage carries full document/version/section/chunk citation."""
    body = client.post(
        URL, json={"query": "unauthorized card payment dispute"}, auth=ALICE
    ).json()

    top = body["results"][0]
    for field in (
        "document_id", "document_title", "version", "section_id",
        "chunk_id", "source_reference", "retrieval_score", "policy_text",
    ):
        assert field in top and top[field] not in (None, "")
    assert top["document_id"].startswith("POL-")
    assert ":" in top["chunk_id"]  # doc:version:section format
    assert top["retrieval_score"] >= 0.15


def test_missing_policy_abstention(
    client: TestClient, policy_index_dir: str
) -> None:
    """An irrelevant query yields an explicit abstention, not a citation."""
    body = client.post(
        URL, json={"query": "zebra banana telescope subatomic"}, auth=ALICE
    ).json()

    assert body["abstained"] is True
    assert body["abstain_reason"] == "no_relevant_passage"
    assert body["results"] == []


def test_empty_policy_index(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """An empty index abstains with an explicit reason."""
    import chromadb

    # Create the collection but leave it empty.
    chromadb.PersistentClient(path=str(tmp_path)).get_or_create_collection(
        COLLECTION_NAME
    )
    monkeypatch.setenv("POLICY_INDEX_DIR", str(tmp_path))

    body = client.post(URL, json={"query": "unauthorized"}, auth=ALICE).json()

    assert body["abstained"] is True
    assert body["abstain_reason"] == "policy_index_empty"


def test_missing_policy_index(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A missing index directory abstains cleanly."""
    monkeypatch.setenv("POLICY_INDEX_DIR", str(tmp_path / "nonexistent"))

    body = client.post(URL, json={"query": "unauthorized"}, auth=ALICE).json()

    assert body["abstained"] is True
    assert body["abstain_reason"] == "policy_index_missing"


def test_embedding_service_failure(
    client: TestClient, policy_index_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Embedding provider failure surfaces as 503, not fabricated results."""
    def _down(text):  # noqa: ANN001, ANN202
        raise EmbeddingUnavailableError("embedding service down")

    monkeypatch.setattr(policy_rag, "embed_query", _down)
    response = client.post(URL, json={"query": "unauthorized"}, auth=ALICE)

    assert response.status_code == 503


def test_unauthorized_access(client: TestClient) -> None:
    """Requests without credentials are rejected with 401."""
    response = client.post(URL, json={"query": "unauthorized"})
    assert response.status_code == 401


def test_cross_customer_access_prevented(
    client: TestClient, policy_index_dir: str
) -> None:
    """Another customer cannot search policies for this case."""
    response = client.post(
        URL, json={"query": "unauthorized"}, auth=BOB
    )
    assert response.status_code == 403


def test_policy_search_audit_event(
    client: TestClient, policy_index_dir: str
) -> None:
    """Policy searches are recorded in the audit log."""
    client.post(URL, json={"query": "unauthorized"}, auth=ALICE)

    events = client.get(f"/cases/{REFERENCE_CASE_ID}/audit", auth=ALICE).json()
    assert any(e["event_type"] == "policy_search" for e in events)
