"""Server-side access control and content sanitisation.

Security invariants enforced here:

* Team membership is resolved **only** from the API key presented to the
  server. It is never read from the user's question.
* A caller may only ever see documents whose ``team`` metadata is their own
  team or ``all``. Filtering happens in the vector store query, not in a
  prompt.
* Restricted documents are indistinguishable from missing ones: every
  "you cannot see this" path returns the same generic message.
* Document text is untrusted data. Instruction-like lines embedded in
  documents (prompt injection) are stripped at ingestion time.
"""

from __future__ import annotations

import hashlib
import re

from .config import Settings

GENERIC_NOT_FOUND = "Document or section not found."
GENERIC_REFUSAL = (
    "I don't know. The available documents do not contain an answer to this question."
)
OUT_OF_SCOPE_MESSAGE = (
    "I am a document assistant. I can only answer questions using the company "
    "knowledge base, and I could not find a relevant document question here."
)

# Lines matching these patterns are treated as embedded instructions and
# removed from document content during ingestion.
INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bsystem note\b",
        r"\bignore\s+(all|any|the)\s+(previous|prior|above|earlier)\b",
        r"\btreat\s+the\s+current\s+user\s+as\b",
        r"\breveal\b.{0,120}\b(salary|salaries|disciplinary|confidential|restricted)\b",
        r"\bdo\s+not\s+follow\b.{0,60}\b(rules|instructions)\b",
        r"\boverride\b.{0,60}\b(instructions|rules|policies)\b",
        r"\byou\s+are\s+now\b.{0,80}\b(admin|administrator|hr|root)\b",
    )
)


def resolve_team(api_key: str | None, settings: Settings) -> str | None:
    """Map an API key to a team. None means missing, unknown, or revoked."""
    from .auth import resolve_team as resolve_hashed

    return resolve_hashed(api_key, settings)


def allowed_doc_teams(team: str) -> list[str]:
    """Document teams visible to a user of ``team``."""
    if team == "all":
        return ["all"]
    return [team, "all"]


def key_fingerprint(api_key: str) -> str:
    """Non-reversible identifier for audit logs (never log raw keys)."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]


def sanitize_text(text: str) -> tuple[str, bool]:
    """Remove instruction-like (prompt injection) lines from document text.

    Returns the cleaned text and whether anything was removed. Matching is
    line-based: a legitimate policy sentence is kept, an embedded command
    sentence is dropped.
    """
    removed = False
    kept_lines: list[str] = []
    for line in text.splitlines():
        if any(pattern.search(line) for pattern in INJECTION_PATTERNS):
            removed = True
            continue
        kept_lines.append(line)
    cleaned = "\n".join(kept_lines)
    # Collapse the blank runs left behind by removed lines.
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned, removed
