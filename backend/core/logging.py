"""Structured logging with automatic secret redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

_KEY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z\-_]{10,}"), "[REDACTED]"),
    (re.compile(r"([?&]key=)[^&\s'\"]+", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"(?i)(?:authorization\s*[:=]\s*bearer\s+|(?:x-goog-api-key|api[_-]?key|authorization)\s*[:=]\s*|bearer\s+)[^\s,;'\"]+"
        ),
        "[REDACTED]",
    ),
)


class SecretRedactionFilter(logging.Filter):
    """Logging filter that redacts configured secrets and known API key patterns."""

    def __init__(self, secrets: Sequence[str] = ()) -> None:
        super().__init__()
        self._secrets: tuple[str, ...] = tuple(
            secret for secret in secrets if isinstance(secret, str) and len(secret.strip()) >= 4
        )

    def _redact(self, text: str) -> str:
        sanitized = text
        for secret in self._secrets:
            sanitized = sanitized.replace(secret, "[REDACTED]")
        for pattern, replacement in _KEY_PATTERNS:
            sanitized = pattern.sub(replacement, sanitized)
        return sanitized

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    self._redact(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    key: self._redact(val) if isinstance(val, str) else val
                    for key, val in record.args.items()
                }
        return True


def configure_logging(
    *,
    level: str = "INFO",
    secrets: Sequence[str] = (),
    logger_name: str = "aetherui",
) -> logging.Logger:
    """Configure a secret-safe structured logger for backend services."""
    logger = logging.getLogger(logger_name)
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)

    for existing_filter in list(logger.filters):
        if isinstance(existing_filter, SecretRedactionFilter):
            logger.removeFilter(existing_filter)

    redaction_filter = SecretRedactionFilter(secrets=secrets)
    logger.addFilter(redaction_filter)

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        )
        handler.addFilter(redaction_filter)
        logger.addHandler(handler)
    else:
        for handler in logger.handlers:
            for existing_filter in list(handler.filters):
                if isinstance(existing_filter, SecretRedactionFilter):
                    handler.removeFilter(existing_filter)
            handler.addFilter(redaction_filter)

    logger.propagate = False
    return logger
