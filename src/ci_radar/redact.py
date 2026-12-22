"""Remove secrets and personal data from text before it is stored (AGENTS.md §9)."""

import re

REDACTED = "[REDACTED]"

_PATTERNS = [
    # GitHub tokens: ghp_, gho_, ghu_, ghs_, ghr_ and fine-grained PATs.
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_.-]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    # AWS access key IDs.
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    # JSON Web Tokens: three base64url parts, the first two start with `{"`.
    re.compile(r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]*"),
    # Emails. The last label must be letters, so `actions/checkout@v7.0.1` is kept.
    re.compile(r"[\w.+-]+(?:\[bot\])?@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b"),
    # Long base64 blobs. Commit SHAs (40 or 64 characters) are shorter.
    re.compile(r"[A-Za-z0-9+/]{120,}={0,2}"),
]

# key=value secrets: keep the key, so the reader still sees what was removed.
_ASSIGNMENT = re.compile(
    r"(?i)\b((?:[\w-]*[_-])?(?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)(?!\[REDACTED\])[^\s&,;]+"
)


def redact_text(text: str) -> str:
    """Return `text` with secrets and emails replaced by `[REDACTED]`."""
    # PostgreSQL cannot store NUL characters in text or JSONB.
    text = text.replace("\x00", "")
    for pattern in _PATTERNS:
        text = pattern.sub(REDACTED, text)
    return _ASSIGNMENT.sub(rf"\1{REDACTED}", text)


def redact_json(value: object) -> object:
    """Redact every string inside a decoded JSON document. Keys are kept."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_json(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_json(item) for key, item in value.items()}
    return value
