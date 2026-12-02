"""Structured logging and sensitive-data masking utilities."""

import hashlib
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

_PAN_PATTERN = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b", re.IGNORECASE)
_GSTIN_PATTERN = re.compile(
    r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z])\b",
    re.IGNORECASE,
)
_ACCOUNT_PATTERN = re.compile(r"\b([0-9]{9,18})\b")
_SECRET_KEY_HINTS = ("api_key", "password", "secret", "token", "account_number")


def mask_account_number(value: str | None) -> str | None:
    """Return masked bank account showing only last 4 digits."""
    if not value:
        return value
    digits = re.sub(r"[\s-]+", "", value)
    if len(digits) <= 4:
        return "•" * len(digits)
    return f"{'•' * (len(digits) - 4)}{digits[-4:]}"


def fingerprint_account_number(value: str) -> str:
    """Return deterministic SHA-256 hex digest of normalized bank account digits."""
    normalized = re.sub(r"[\s-]+", "", value).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def mask_pan(value: str | None) -> str | None:
    """Mask PAN as ABCDE••••F."""
    if not value:
        return value
    cleaned = re.sub(r"\s+", "", value).upper()
    if len(cleaned) != 10:
        return "•" * len(cleaned)
    return f"{cleaned[:5]}••••{cleaned[-1]}"


def mask_gstin(value: str | None) -> str | None:
    """Mask embedded PAN portion of a 15-char GSTIN."""
    if not value:
        return value
    cleaned = re.sub(r"\s+", "", value).upper()
    if len(cleaned) != 15:
        return "•" * len(cleaned)
    return f"{cleaned[:2]}••••••••••{cleaned[12:]}"


def mask_email(value: str | None) -> str | None:
    """Mask local part of an email address."""
    if not value or "@" not in value:
        return value
    local, domain = value.split("@", 1)
    prefix = local[0] if local else ""
    return f"{prefix}•••@{domain}"


def mask_phone(value: str | None) -> str | None:
    """Mask phone number keeping last 4 digits."""
    if not value:
        return value
    digits = re.sub(r"\D+", "", value)
    if len(digits) <= 4:
        return "•" * len(digits)
    return f"{'•' * (len(digits) - 4)}{digits[-4:]}"


def redact_text(text: str) -> str:
    """Redact PAN, GSTIN, and 9-18 digit account numbers from free-form text."""
    redacted = _GSTIN_PATTERN.sub(lambda m: mask_gstin(m.group(1)) or "•••", text)
    redacted = _PAN_PATTERN.sub(lambda m: mask_pan(m.group(1)) or "•••", redacted)
    redacted = _ACCOUNT_PATTERN.sub(lambda m: mask_account_number(m.group(1)) or "•••", redacted)
    return redacted


def sanitize_log_context(context: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys and pattern matches in log context."""
    sanitized: dict[str, Any] = {}
    for key, val in context.items():
        lower_key = key.lower()
        if any(hint in lower_key for hint in _SECRET_KEY_HINTS):
            sanitized[key] = mask_account_number(str(val)) if "account" in lower_key and val else "[REDACTED]"
        elif "pan" == lower_key and isinstance(val, str):
            sanitized[key] = mask_pan(val)
        elif "gstin" == lower_key and isinstance(val, str):
            sanitized[key] = mask_gstin(val)
        elif "email" in lower_key and isinstance(val, str):
            sanitized[key] = mask_email(val)
        elif "phone" in lower_key and isinstance(val, str):
            sanitized[key] = mask_phone(val)
        elif isinstance(val, dict):
            sanitized[key] = sanitize_log_context(val)
        elif isinstance(val, str):
            sanitized[key] = redact_text(val)
        else:
            sanitized[key] = val
    return sanitized


class JsonMaskingFormatter(logging.Formatter):
    """Formats log records as single-line JSON with sensitive data masked."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        extra_context = getattr(record, "context", None)
        if isinstance(extra_context, dict):
            payload["context"] = sanitize_log_context(extra_context)
        return json.dumps(payload, default=str)


def get_logger(name: str, level: str = "INFO") -> logging.Logger:
    """Return a logger configured with JsonMaskingFormatter."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonMaskingFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger
