"""Tests for the policy indexer."""

import json

import pytest

from app.services import policy_indexer
from app.services.policy_indexer import (
    PolicyIndexError,
    chunk_documents,
    index_policies,
    load_policy_documents,
)


def test_load_policy_documents() -> None:
    """All five synthetic policies load and validate."""
    docs = load_policy_documents("data/policies")

    assert len(docs) == 5
    assert {d.document_id for d in docs} == {
        "POL-001", "POL-002", "POL-003", "POL-004", "POL-005"
    }
    assert all(d.sections for d in docs)


def test_chunk_ids_are_stable() -> None:
    """Chunk IDs follow doc:version:section and are unique."""
    chunks = chunk_documents(load_policy_documents("data/policies"))

    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))
    assert all(c.chunk_id == f"{c.document_id}:{c.version}:{c.section_id}" for c in chunks)


def test_index_policies(tmp_path) -> None:
    """Indexing embeds and persists every chunk."""
    report = index_policies("data/policies", str(tmp_path))

    assert report.documents == 5
    assert report.indexed == report.chunks_total == 11
    assert report.embedding_model == "local-hash-256"


def test_indexing_is_idempotent(tmp_path) -> None:
    """Reindexing skips existing chunks — no duplicates."""
    index_policies("data/policies", str(tmp_path))
    report = index_policies("data/policies", str(tmp_path))

    assert report.indexed == 0
    assert report.skipped_existing == 11
    assert report.removed_stale == 0


def test_stale_chunks_removed(tmp_path) -> None:
    """Chunks absent from the source docs are removed as stale."""
    import chromadb

    index_policies("data/policies", str(tmp_path))
    collection = chromadb.PersistentClient(path=str(tmp_path)).get_collection(
        policy_indexer.COLLECTION_NAME
    )
    collection.add(
        ids=["STALE:0.0:ghost"],
        documents=["obsolete chunk"],
        embeddings=[[0.01] * 256],
        metadatas=[
            {
                "document_id": "STALE",
                "document_title": "stale",
                "version": "0.0",
                "section_id": "ghost",
                "section_title": "ghost",
            }
        ],
    )

    report = index_policies("data/policies", str(tmp_path))

    assert report.removed_stale == 1
    remaining = set(collection.get(include=[])["ids"])
    assert "STALE:0.0:ghost" not in remaining


def test_missing_policies_dir(tmp_path) -> None:
    """A nonexistent policies directory raises PolicyIndexError."""
    with pytest.raises(PolicyIndexError):
        load_policy_documents(str(tmp_path / "nope"))


def test_invalid_policy_document(tmp_path) -> None:
    """A malformed policy file raises PolicyIndexError."""
    (tmp_path / "bad.json").write_text(json.dumps({"document_id": "X"}))
    with pytest.raises(PolicyIndexError):
        load_policy_documents(str(tmp_path))
