"""Configurable LLM provider client.

Provider selection and credentials come from environment variables:

- ``LLM_PROVIDER``: ``google`` (real GenAI call) or ``mock``
  (deterministic offline responder for development/tests).
- ``GENAI_MODEL``: model name, e.g. ``gemini-2.0-flash``.
- ``GOOGLE_API_KEY``: required for the ``google`` provider. Never
  hardcoded — read from the environment only.

The ``mock`` provider returns a fixed, clearly-labelled JSON skeleton so
development and tests work without network access. It does not pretend
to be a real model: ``model_name`` is reported as ``mock-llm`` and a
``mock_provider`` validation flag can be applied by callers.
"""

import json
import os

from dotenv import load_dotenv

load_dotenv()


class LLMUnavailableError(Exception):
    """Raised when the configured LLM provider cannot serve a request."""


class LLMInvalidResponseError(Exception):
    """Raised when the LLM response fails JSON/schema validation."""


def configured_model_name() -> str:
    """Return the configured model name for provenance reporting."""
    if _provider() == "mock":
        return "mock-llm"
    return os.getenv("GENAI_MODEL", "gemini-2.0-flash")


def _provider() -> str:
    return os.getenv("LLM_PROVIDER", "google").strip().lower()


def generate_text(prompt: str) -> str:
    """Send a prompt to the configured provider and return raw text.

    Args:
        prompt: The fully composed prompt string.

    Returns:
        The provider's raw text response.

    Raises:
        LLMUnavailableError: Provider is unconfigured or unreachable.
    """
    provider = _provider()
    if provider == "mock":
        return _mock_generate(prompt)
    if provider == "google":
        return _google_generate(prompt)
    raise LLMUnavailableError(f"Unsupported LLM_PROVIDER '{provider}'")


_MOCK_RESPONSE = {
    "allegation_type": "unauthorized",
    "complaint_summary": (
        "Customer reports an online card transaction they say they did "
        "not authorize, citing a location mismatch. (mock response)"
    ),
    "extracted_facts": {
        "disputed_channel": "online_card",
        "customer_reports_unauthorized": True,
    },
    "unknown_fields": [
        "authentication_outcome",
        "login_evidence",
        "verified_customer_confirmation",
    ],
    "validation_flags": ["mock_provider"],
}


def _mock_generate(prompt: str) -> str:  # noqa: ARG001 (prompt unused)
    """Deterministic offline response used when LLM_PROVIDER=mock."""
    return json.dumps(_MOCK_RESPONSE)


def _google_generate(prompt: str) -> str:
    """Call Google GenAI and return the response text."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise LLMUnavailableError("GOOGLE_API_KEY is not configured")
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=os.getenv("GENAI_MODEL", "gemini-2.0-flash"),
            contents=prompt,
        )
        text = response.text
    except LLMUnavailableError:
        raise
    except Exception as exc:  # provider/network errors
        raise LLMUnavailableError(f"LLM provider error: {exc}") from exc
    if not text:
        raise LLMUnavailableError("LLM provider returned an empty response")
    return text
