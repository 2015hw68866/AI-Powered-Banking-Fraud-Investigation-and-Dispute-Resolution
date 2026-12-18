"""Configurable embedding provider for the policy RAG index.

Provider selection via ``EMBEDDING_PROVIDER``:

- ``local``  — deterministic hashed bag-of-ngrams embedder (offline,
  reproducible, intended for development/tests). Model name is
  ``local-hash-256``.
- ``google`` — Google GenAI embeddings; model from ``EMBEDDING_MODEL``
  (default ``text-embedding-004``), requires ``GOOGLE_API_KEY``.
"""

import hashlib
import math
import os
import re

from dotenv import load_dotenv

load_dotenv()

LOCAL_DIM = 256
LOCAL_MODEL = "local-hash-256"

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingUnavailableError(Exception):
    """Raised when the configured embedding provider cannot run."""


def embedding_model_name() -> str:
    """Return the configured embedding model name for provenance."""
    if _provider() == "local":
        return LOCAL_MODEL
    return os.getenv("EMBEDDING_MODEL", "text-embedding-004")


def _provider() -> str:
    return os.getenv("EMBEDDING_PROVIDER", "local").strip().lower()


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts.

    Raises:
        EmbeddingUnavailableError: provider misconfigured or unreachable.
    """
    provider = _provider()
    if provider == "local":
        return [_local_embed(t) for t in texts]
    if provider == "google":
        return _google_embed(texts)
    raise EmbeddingUnavailableError(
        f"Unsupported EMBEDDING_PROVIDER '{provider}'"
    )


def embed_query(text: str) -> list[float]:
    """Embed a single query string."""
    return embed_texts([text])[0]


def _bucket(token: str) -> int:
    return int.from_bytes(hashlib.sha256(token.encode()).digest()[:4]) % LOCAL_DIM


def _local_embed(text: str) -> list[float]:
    """Hashed bag-of-ngrams embedding (unigrams + adjacent bigrams)."""
    vec = [0.0] * LOCAL_DIM
    tokens = _TOKEN_RE.findall(text.lower())
    for tok in tokens:
        vec[_bucket(tok)] += 1.0
    for a, b in zip(tokens, tokens[1:]):
        vec[_bucket(f"{a} {b}")] += 0.5
    norm = math.sqrt(sum(v * v for v in vec))
    if norm:
        vec = [v / norm for v in vec]
    return vec


def _google_embed(texts: list[str]) -> list[list[float]]:
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise EmbeddingUnavailableError("GOOGLE_API_KEY is not configured")
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        response = client.models.embed_content(
            model=os.getenv("EMBEDDING_MODEL", "text-embedding-004"),
            contents=texts,
        )
        return [list(e.values) for e in response.embeddings]
    except EmbeddingUnavailableError:
        raise
    except Exception as exc:
        raise EmbeddingUnavailableError(
            f"Embedding provider error: {exc}"
        ) from exc
