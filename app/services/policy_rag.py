"""Policy retrieval-augmented generation (RAG).

Embeds a query with the configured embedding model and performs vector
similarity search over the persistent Chroma policy index — this is
embedding-based retrieval, not keyword matching.

Relevance rule (documented): a passage is returned only when its cosine
similarity ``retrieval_score`` is >= ``POLICY_MIN_SCORE`` (default 0.15,
tuned for the ``local-hash-256`` dev embedder). Results are ranked by
score descending and capped by ``top_k``. If nothing clears the
threshold — or the index is empty/missing — the response is an explicit
abstention, never a fabricated citation.

Retrieved policy text is untrusted content: passages containing
instruction-like text are flagged in ``warnings``.
"""

import os
from datetime import datetime, timezone

import chromadb
from dotenv import load_dotenv
from sqlalchemy.orm import Session

from app.models.schemas import PolicyPassage, PolicySearchResponse
from app.services.embeddings import EmbeddingUnavailableError, embed_query
from app.services.evidence_common import load_case_or_raise
from app.services.guardrails import detect_untrusted_instructions
from app.services.policy_indexer import COLLECTION_NAME, DEFAULT_INDEX_DIR

load_dotenv()

DEFAULT_MIN_SCORE = 0.15


class PolicyIndexUnavailableError(Exception):
    """Raised when the policy index cannot be queried at all."""


def _min_score() -> float:
    try:
        return float(os.getenv("POLICY_MIN_SCORE", DEFAULT_MIN_SCORE))
    except ValueError:
        return DEFAULT_MIN_SCORE


def retrieve_policy(
    db: Session,
    case_id: str,
    query: str,
    top_k: int = 3,
    persist_dir: str | None = None,
) -> PolicySearchResponse:
    """Retrieve relevant policy passages for a case-related query.

    Args:
        db: Database session (used to resolve the case).
        case_id: Public case identifier.
        query: Free-text retrieval query.
        top_k: Maximum passages to return.
        persist_dir: Optional Chroma index directory override.

    Returns:
        PolicySearchResponse — ``abstained`` is True with a reason when
        no passage meets the relevance threshold.

    Raises:
        CaseNotFoundError: case does not exist.
        EmbeddingUnavailableError: embedding provider failed.
    """
    case = load_case_or_raise(db, case_id)
    index_dir = persist_dir or os.getenv("POLICY_INDEX_DIR", DEFAULT_INDEX_DIR)

    warnings: list[str] = []
    if not os.path.isdir(index_dir):
        return _abstain(case.case_id, query, "policy_index_missing", warnings)

    try:
        client = chromadb.PersistentClient(path=index_dir)
        collection = client.get_collection(name=COLLECTION_NAME)
    except Exception:
        return _abstain(case.case_id, query, "policy_index_missing", warnings)

    if collection.count() == 0:
        return _abstain(case.case_id, query, "policy_index_empty", warnings)

    query_vector = embed_query(query)
    hits = collection.query(
        query_embeddings=[query_vector],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )

    min_score = _min_score()
    results: list[PolicyPassage] = []
    ids = hits.get("ids", [[]])[0]
    docs = hits.get("documents", [[]])[0]
    metas = hits.get("metadatas", [[]])[0]
    dists = hits.get("distances", [[]])[0]

    for chunk_id, text, meta, distance in zip(ids, docs, metas, dists):
        score = max(0.0, 1.0 - distance)
        if score < min_score:
            continue
        if detect_untrusted_instructions(text):
            warnings.append(
                f"untrusted_instruction_text_in_passage:{chunk_id}"
            )
        results.append(
            PolicyPassage(
                document_id=meta["document_id"],
                document_title=meta["document_title"],
                version=meta["version"],
                section_id=meta["section_id"],
                chunk_id=chunk_id,
                source_reference=(
                    f"policies:{meta['document_id']}@"
                    f"{meta['version']}#{meta['section_id']}"
                ),
                retrieval_score=round(score, 4),
                policy_text=text,
            )
        )

    if not results:
        return _abstain(case.case_id, query, "no_relevant_passage", warnings)

    return PolicySearchResponse(
        case_id=case.case_id,
        query=query,
        results=results,
        abstained=False,
        abstain_reason=None,
        warnings=warnings,
        retrieved_at=datetime.now(timezone.utc),
    )


def _abstain(
    case_id: str, query: str, reason: str, warnings: list[str]
) -> PolicySearchResponse:
    """Build an explicit abstention response (no fabricated citations)."""
    return PolicySearchResponse(
        case_id=case_id,
        query=query,
        results=[],
        abstained=True,
        abstain_reason=reason,
        warnings=warnings,
        retrieved_at=datetime.now(timezone.utc),
    )
