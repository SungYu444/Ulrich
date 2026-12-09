"""Best-effort secret redaction applied before storage in the evidence index, logging, and LLM calls."""

from __future__ import annotations

import re
from typing import Any

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"
        ),
    ),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,255}|github_pat_[A-Za-z0-9_]{40,255})\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("url_credentials", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
]

# key = "value" / key: value assignments for sensitive-sounding keys
_ASSIGNMENT = re.compile(
    r"""(?ix)
    (\b[\w.-]*(?:password|passwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|token|credential)s?[\w.-]*
     \s*[:=]\s*)
    (["']?)([^\s"',;)]{6,})(\2)
    """
)

_PLACEHOLDER_VALUES = {"changeme", "example", "redacted", "xxxxxx", "your-token", "<token>", "none", "null"}


def redact(text: str | None) -> str:
    if not text:
        return text or ""
    out = text
    for name, pattern in _PATTERNS:
        # Keep line breaks so redacted code still lines up with stored symbol and evidence line ranges.
        out = pattern.sub(lambda m, n=name: f"[REDACTED:{n}]" + "\n" * m.group(0).count("\n"), out)

    def _assign(m: re.Match[str]) -> str:
        value = m.group(3)
        if (
            value.lower() in _PLACEHOLDER_VALUES
            or value.startswith(("[REDACTED", "${", "{{", "os.", "env", "settings.", "self.", "get_"))
            or "(" in value
        ):
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}[REDACTED:assignment]{m.group(4)}"

    return _ASSIGNMENT.sub(_assign, out)


SENSITIVE_KEYS = {"authorization", "api_key", "token", "password", "secret", "github_token", "llm_api_key"}


def redact_tree(value: Any) -> Any:
    """Redact every string inside nested dicts/lists (keys are left unchanged)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_tree(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_tree(v) for v in value]
    return value
