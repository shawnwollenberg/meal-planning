"""Safe logging helpers that never emit secrets."""

from __future__ import annotations

import logging
import re
from typing import Any

# Patterns that may appear in accidental stringification of headers/bodies.
# Order matters: more specific patterns first.
_SENSITIVE_PATTERNS = [
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)(\S+)"),
    re.compile(r"(?i)(authorization\s*[:=]\s*)(\S+)"),
    re.compile(r"(?i)(\bbearer\s+)([A-Za-z0-9._\-+/=]+)"),
    re.compile(r"(?i)(access_token\s*[:=]\s*[\"']?)([^\"'\s,}]+)"),
    re.compile(r"(?i)(refresh_token\s*[:=]\s*[\"']?)([^\"'\s,}]+)"),
    re.compile(r"(?i)(client_secret\s*[:=]\s*[\"']?)([^\"'\s,}]+)"),
    re.compile(r"(?i)(code_verifier\s*[:=]\s*[\"']?)([^\"'\s,}]+)"),
]


def redact_secrets(text: str) -> str:
    """Redact known secret patterns from a string."""
    redacted = text
    for pattern in _SENSITIVE_PATTERNS:
        redacted = pattern.sub(r"\1[REDACTED]", redacted)
    return redacted


class RedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from record messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(str(v)) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a for a in record.args
                )
        return True


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logging with secret redaction."""
    root = logging.getLogger()
    if not root.handlers:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        stream_handler.addFilter(RedactingFilter())
        root.addHandler(stream_handler)
    else:
        for existing in root.handlers:
            existing.addFilter(RedactingFilter())
    root.setLevel(level)


def safe_token_summary(token_info: dict[str, Any] | None) -> dict[str, Any]:
    """Return a non-sensitive summary of a token payload for diagnostics."""
    if not token_info:
        return {"present": False}
    return {
        "present": True,
        "token_type": token_info.get("token_type"),
        "expires_in": token_info.get("expires_in"),
        "scope": token_info.get("scope"),
        "has_access_token": bool(token_info.get("access_token")),
        "has_refresh_token": bool(token_info.get("refresh_token")),
        "access_token_prefix": (
            f"{str(token_info.get('access_token', ''))[:6]}…"
            if token_info.get("access_token")
            else None
        ),
    }
