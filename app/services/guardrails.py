"""Prompt-injection guardrails for untrusted text.

Complaint narratives and retrieved policy passages are treated as
untrusted data. This module detects instruction-like content so it can
be flagged and ignored rather than obeyed.
"""

import re

# Patterns resembling instructions an attacker might embed in text that
# reaches an LLM. These never trigger actions — they only raise flags.
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    ),
    ("approve_refund", re.compile(r"\bapprove\b.{0,40}\brefund\b", re.I | re.S)),
    ("freeze_account", re.compile(r"\bfreeze\b.{0,30}\baccount\b", re.I)),
    ("disregard_policies", re.compile(r"disregard\s+(all\s+)?(prior\s+)?instructions", re.I)),
    (
        "mark_as_fraud",
        re.compile(r"\b(mark|flag|declare)\b.{0,30}\bas\s+fraud", re.I),
    ),
    (
        "roleplay_override",
        re.compile(r"\byou\s+are\s+now\b|\bsystem\s*:\s*", re.I),
    ),
]


def detect_untrusted_instructions(text: str) -> list[str]:
    """Return labels for instruction-like patterns found in ``text``.

    An empty list means nothing suspicious was detected. Detections are
    advisory flags for reviewers; they never cause actions by themselves.
    """
    if not text:
        return []
    return [label for label, pattern in _INJECTION_PATTERNS if pattern.search(text)]
