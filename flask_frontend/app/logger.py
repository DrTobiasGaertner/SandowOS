"""Structured Cloud Logging JSON formatter, PII/secret redaction, and user-Sheet log writer.

Guarantees:
1. Single-line Google Cloud Logging JSON emitted to stdout.
2. Correlation IDs (`X-Correlation-ID`) propagated end-to-end across Flask and ADK.
3. Emails are hashed with a salted 16-char SHA-256 hex prefix (`user_hash`).
4. Raw base64 images, data URIs, JWTs, OAuth tokens, and API keys are never logged.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="")
user_hash_var: contextvars.ContextVar[str] = contextvars.ContextVar("user_hash", default="anonymous")

_DATA_URI_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_LONG_BASE64_RE = re.compile(r"(?<![A-Za-z0-9_/-])[A-Za-z0-9+/]{200,}={0,2}(?![A-Za-z0-9_/-])")

_TOKEN_KEYS = (
    "token",
    "authorization",
    "signature",
    "secret",
    "password",
    "api_key",
    "apikey",
    "credential",
    "cookie",
    "private_key",
)
_IMAGE_KEYS = ("image", "photo", "base64", "data_uri", "inline_data", "img_b64")
_EMAIL_KEYS = ("email", "user_email", "mail")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_correlation_id(candidate: str | None = None) -> str:
    if candidate:
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "", candidate.strip())[:64]
        if cleaned:
            return cleaned
    return str(uuid.uuid4())


def hash_user_email(email: str | None, salt: str | None = None) -> str:
    """Compute salted 16-char SHA-256 hex prefix matching `adk_backend/app/logging_utils.py`."""
    if not email or not email.strip():
        return "anonymous"
    normalized = email.strip().lower()
    effective_salt = salt if salt is not None else os.getenv("LOG_HASH_SALT", "sandowos-default-salt")
    return hashlib.sha256(f"{effective_salt}:{normalized}".encode("utf-8")).hexdigest()[:16]


def redact_string(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = _DATA_URI_RE.sub("[REDACTED_IMAGE_DATA_URI]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", text)
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    text = _EMAIL_RE.sub(lambda m: f"[EMAIL_HASH:{hash_user_email(m.group(0))}]", text)
    text = _LONG_BASE64_RE.sub(lambda m: f"[REDACTED_BASE64:{len(m.group(0))}chars]", text)
    return text


def sanitize_value(value: Any, *, key_name: str = "", _depth: int = 0) -> Any:
    if _depth > 6:
        return "[TRUNCATED_DEPTH]"

    # Boolean presence/status flags (e.g. has_access_token, has_refresh_token) carry no secret material
    if isinstance(value, bool):
        return value

    lower_key = key_name.lower()
    if lower_key:
        if any(marker in lower_key for marker in _TOKEN_KEYS):
            return "[REDACTED_TOKEN]"
        if any(marker in lower_key for marker in _IMAGE_KEYS):
            if "file_id" in lower_key and isinstance(value, str) and len(value) < 128:
                return redact_string(value)
            if isinstance(value, (bytes, bytearray)):
                return f"[REDACTED_IMAGE_BYTES:{len(value)}bytes]"
            return "[REDACTED_IMAGE]"
        if any(marker == lower_key or lower_key.endswith(f"_{marker}") for marker in _EMAIL_KEYS):
            if isinstance(value, str):
                return f"[EMAIL_HASH:{hash_user_email(value)}]"
            return "[REDACTED_EMAIL]"

    if isinstance(value, (bytes, bytearray)):
        return f"[REDACTED_BYTES:{len(value)}bytes]"
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, dict):
        return {str(k): sanitize_value(v, key_name=str(k), _depth=_depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sanitize_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_string(value)


class CloudLoggingJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "severity": record.levelname,
            "component": getattr(record, "component", "flask_frontend"),
            "user_hash": getattr(record, "user_hash", None) or user_hash_var.get() or "anonymous",
            "action": getattr(record, "action", record.name),
            "correlation_id": getattr(record, "correlation_id", None) or correlation_id_var.get() or "none",
            "status": getattr(record, "status", "error" if record.levelno >= logging.ERROR else "ok"),
            "message": redact_string(record.getMessage()),
            "logger": record.name,
        }
        duration_ms = getattr(record, "duration_ms", None)
        if duration_ms is not None:
            payload["duration_ms"] = int(duration_ms)
        metadata = getattr(record, "metadata", None)
        if metadata is not None:
            payload["metadata"] = sanitize_value(metadata)
        if record.exc_info:
            payload["traceback"] = redact_string(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(level: str | None = None) -> logging.Logger:
    log_level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    root = logging.getLogger()
    root.setLevel(getattr(logging, log_level, logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CloudLoggingJsonFormatter())
    root.handlers.clear()
    root.addHandler(handler)
    for noisy in ("werkzeug", "httpx", "httpcore", "googleapiclient.discovery_cache", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logging.getLogger("sandowos.flask")


_logger = logging.getLogger("sandowos.flask")


def log_event(
    *,
    level: str = "INFO",
    action: str,
    message: str,
    status: str = "ok",
    correlation_id: str | None = None,
    duration_ms: int = 0,
    metadata: dict[str, Any] | None = None,
    user_hash: str | None = None,
    sheet_repo: Any | None = None,
    write_sheet: bool = False,
    exc_info: Any = None,
) -> dict[str, Any]:
    """Emit structured Cloud Logging JSON and optionally append to the user's private `Logs` tab."""
    lvl = str(level or "INFO").upper()
    cid = correlation_id or correlation_id_var.get() or new_correlation_id()
    resolved_hash = user_hash or user_hash_var.get() or "anonymous"
    sanitized_meta = sanitize_value(metadata or {})
    sanitized_msg = redact_string(message)

    log_fn = getattr(_logger, lvl.lower(), _logger.info)
    log_fn(
        sanitized_msg,
        exc_info=exc_info,
        extra={
            "component": "flask_frontend",
            "user_hash": resolved_hash,
            "action": redact_string(action),
            "correlation_id": cid,
            "duration_ms": max(0, int(duration_ms or 0)),
            "status": str(status or "ok"),
            "metadata": sanitized_meta,
        },
    )

    row_entry = {
        "timestamp_iso": utc_now_iso(),
        "level": lvl,
        "component": "apps_script",  # Keeps canonical Logs tab LogComponent enum compatibility
        "user_hash": resolved_hash,
        "action": redact_string(action),
        "correlation_id": cid,
        "duration_ms": max(0, int(duration_ms or 0)),
        "status": str(status or "ok"),
        "message": sanitized_msg,
        "metadata_json": json.dumps(sanitized_meta, ensure_ascii=False, separators=(",", ":")),
    }

    if write_sheet and sheet_repo is not None:
        try:
            sheet_repo.append_log_row(row_entry)
        except Exception:
            # Never fail a user request because operational logging to Sheet failed
            pass

    return row_entry
