"""Policy indexer: load, validate, chunk, embed, and persist policies.

Reads the synthetic policy documents from ``data/policies/`` (or
``POLICIES_DIR``), turns each section into a traceable chunk with a
stable ``chunk_id``, embeds them with the configured embedding provider,
and stores them in a persistent Chroma collection.

Indexing is idempotent: existing chunk IDs are skipped, and chunks that
no longer exist in the source documents are reported and removed as
stale.

Command-line usage::

    python -m app.services.policy_indexer [--policies-dir DIR] [--index-dir DIR]
"""

import argparse
import json
import os
from pathlib import Path

import chromadb
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

from app.services.embeddings import embed_texts, embedding_model_name

load_dotenv()

DEFAULT_POLICIES_DIR = "data/policies"
DEFAULT_INDEX_DIR = "data/policy_index"
COLLECTION_NAME = "policy_chunks"


class PolicyIndexError(Exception):
    """Raised when policy documents are missing or invalid."""


class PolicySection(BaseModel):
    """One section of a policy document (becomes one index chunk)."""

    section_id: str = Field(min_length=1)
    section_title: str = Field(min_length=1)
    policy_text: str = Field(min_length=1)


class PolicyDocument(BaseModel):
    """A versioned synthetic policy document with metadata."""

    document_id: str = Field(min_length=1)
    document_title: str = Field(min_length=1)
    version: str = Field(min_length=1)
    disclaimer: str | None = None
    sections: list[PolicySection] = Field(min_length=1)

    @field_validator("sections")
    @classmethod
    def _unique_section_ids(cls, sections: list[PolicySection]) -> list[PolicySection]:
        ids = [s.section_id for s in sections]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate section_id within document")
        return sections


class PolicyChunk(BaseModel):
    """An embedded, citable unit of policy text."""

    chunk_id: str
    document_id: str
    document_title: str
    version: str
    section_id: str
    section_title: str
    policy_text: str


class IndexReport(BaseModel):
    """Summary of an indexing run."""

    documents: int
    chunks_total: int
    indexed: int
    skipped_existing: int
    removed_stale: int
    index_dir: str
    embedding_model: str


def _policies_dir(policies_dir: str | None) -> Path:
    return Path(policies_dir or os.getenv("POLICIES_DIR", DEFAULT_POLICIES_DIR))


def _index_dir(persist_dir: str | None) -> str:
    return persist_dir or os.getenv("POLICY_INDEX_DIR", DEFAULT_INDEX_DIR)


def load_policy_documents(policies_dir: str | None = None) -> list[PolicyDocument]:
    """Load and validate every ``*.json`` policy file in a directory.

    Raises:
        PolicyIndexError: directory missing/empty or a document invalid.
    """
    directory = _policies_dir(policies_dir)
    if not directory.is_dir():
        raise PolicyIndexError(f"Policies directory not found: {directory}")
    files = sorted(directory.glob("*.json"))
    if not files:
        raise PolicyIndexError(f"No policy documents found in {directory}")

    documents: list[PolicyDocument] = []
    for path in files:
        try:
            documents.append(
                PolicyDocument.model_validate_json(path.read_text(encoding="utf-8"))
            )
        except Exception as exc:
            raise PolicyIndexError(f"Invalid policy file {path.name}: {exc}") from exc
    return documents


def chunk_documents(documents: list[PolicyDocument]) -> list[PolicyChunk]:
    """Split documents into chunks — one per section, with stable IDs."""
    chunks: list[PolicyChunk] = []
    for doc in documents:
        for section in doc.sections:
            chunks.append(
                PolicyChunk(
                    chunk_id=f"{doc.document_id}:{doc.version}:{section.section_id}",
                    document_id=doc.document_id,
                    document_title=doc.document_title,
                    version=doc.version,
                    section_id=section.section_id,
                    section_title=section.section_title,
                    policy_text=section.policy_text,
                )
            )
    return chunks


def _get_collection(persist_dir: str):
    client = chromadb.PersistentClient(path=persist_dir)
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def index_policies(
    policies_dir: str | None = None, persist_dir: str | None = None
) -> IndexReport:
    """Embed and persist policy chunks idempotently.

    Existing chunk IDs are skipped; index entries missing from the
    current source documents are removed as stale.

    Returns:
        IndexReport describing what the run did.
    """
    documents = load_policy_documents(policies_dir)
    chunks = chunk_documents(documents)
    index_dir = _index_dir(persist_dir)
    collection = _get_collection(index_dir)

    existing_ids = set(collection.get(include=[])["ids"])
    fresh_ids = {c.chunk_id for c in chunks}

    to_add = [c for c in chunks if c.chunk_id not in existing_ids]
    if to_add:
        vectors = embed_texts([c.policy_text for c in to_add])
        collection.add(
            ids=[c.chunk_id for c in to_add],
            embeddings=vectors,
            documents=[c.policy_text for c in to_add],
            metadatas=[
                {
                    "document_id": c.document_id,
                    "document_title": c.document_title,
                    "version": c.version,
                    "section_id": c.section_id,
                    "section_title": c.section_title,
                }
                for c in to_add
            ],
        )

    stale_ids = list(existing_ids - fresh_ids)
    if stale_ids:
        collection.delete(ids=stale_ids)

    return IndexReport(
        documents=len(documents),
        chunks_total=len(chunks),
        indexed=len(to_add),
        skipped_existing=len(chunks) - len(to_add),
        removed_stale=len(stale_ids),
        index_dir=index_dir,
        embedding_model=embedding_model_name(),
    )


def main() -> None:
    """CLI entrypoint: ``python -m app.services.policy_indexer``."""
    parser = argparse.ArgumentParser(description="Index synthetic banking policies.")
    parser.add_argument("--policies-dir", default=None)
    parser.add_argument("--index-dir", default=None)
    args = parser.parse_args()

    report = index_policies(args.policies_dir, args.index_dir)
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
