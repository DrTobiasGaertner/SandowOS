"""Structured Cloud Logging utilities, correlation propagation, and PII/secret redaction.

Guarantees:
1. Every request generates or propagates a `correlation_id` via contextvars and `X-Correlation-ID`.
2. Structured single-line JSON is emitted to stdout in Google Cloud Logging format.
3. User emails are hashed using a salted SHA-256 16-character hex prefix (`user_hash`).
4. Base64 images, data URIs, raw JWT/Bearer tokens, X-App-Signature secrets, and raw emails
   are scrubbed from all log messages, tracebacks, and metadata before serialization.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

# Request-scoped context variables
correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="")
user_hash_var: contextvars.ContextVar[str] = contextvars.ContextVar("user_hash", default="anonymous")
cloud_trace_var: contextvars.ContextVar[str] = contextvars.ContextVar("cloud_trace", default="")

# Redaction patterns
_DATA_URI_IMAGE_RE = re.compile(
    r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+",
    re.IGNORECASE,
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Long continuous base64 payloads (>= 200 chars with no whitespace, typical of inline images/blobs)
_LONG_BASE64_RE = re.compile(r"(?<![A-Za-z0-9_/-])[A-Za-z0-9+/]{200,}={0,2}(?![A-Za-z0-9_/-])")

_IMAGE_KEY_MARKERS = (
    "image",
    "photo",
    "base64",
    "data_uri",
    "inline_data",
    "img_b64",
    "picture_bytes",
)
_TOKEN_KEY_MARKERS = (
    "token",
    "authorization",
    "signature",
    "secret",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "credential",
    "cookie",
    "private_key",
)
_EMAIL_KEY_MARKERS = ("email", "user_email", "mail")

_SEVERITY_MAP = {
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARNING": "WARNING",
    "ERROR": "ERROR",
    "CRITICAL": "CRITICAL",
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with 'Z' suffix."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def get_or_create_correlation_id(candidate: str | None = None) -> str:
    """Return a sanitized incoming correlation ID or generate a fresh UUIDv4."""
    if candidate:
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "", candidate.strip())[:64]
        if cleaned:
            return cleaned
    return str(uuid.uuid4())


def hash_user_email(email: str | None, salt: str | None = None) -> str:
    """Hash a user email into a non-reversible 16-char SHA-256 hex prefix."""
    if not email or not email.strip():
        return "anonymous"
    normalized = email.strip().lower()
    effective_salt = salt if salt is not None else os.getenv("LOG_HASH_SALT", "sandowos-default-salt")
    digest = hashlib.sha256(f"{effective_salt}:{normalized}".encode("utf-8")).hexdigest()
    return digest[:16]


def redact_string(value: str) -> str:
    """Scrub base64 image blobs, JWTs, Bearer tokens, and raw email addresses from text."""
    if not value:
        return value
    scrubbed = _DATA_URI_IMAGE_RE.sub("[REDACTED_IMAGE_DATA_URI]", value)
    scrubbed = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", scrubbed)
    scrubbed = _JWT_RE.sub("[REDACTED_JWT]", scrubbed)
    scrubbed = _EMAIL_RE.sub(lambda match: f"[EMAIL_HASH:{hash_user_email(match.group(0))}]", scrubbed)
    scrubbed = _LONG_BASE64_RE.sub(
        lambda match: f"[REDACTED_BASE64:{len(match.group(0))}chars]",
        scrubbed,
    )
    return scrubbed


def sanitize_value(value: Any, *, key_name: str = "", _depth: int = 0) -> Any:
    """Recursively sanitize logs/metadata so tokens, signatures, emails, and images never leak."""
    if _depth > 8:
        return "[TRUNCATED_DEPTH]"

    lower_key = key_name.lower()
    if lower_key:
        if any(marker in lower_key for marker in _TOKEN_KEY_MARKERS):
            return "[REDACTED_TOKEN]"
        if any(marker in lower_key for marker in _IMAGE_KEY_MARKERS):
            if isinstance(value, (bytes, bytearray)):
                return f"[REDACTED_IMAGE_BYTES:{len(value)}bytes]"
            if isinstance(value, str):
                if "file_id" in lower_key and len(value) < 128 and "base64" not in value.lower():
                    return redact_string(value)
                return f"[REDACTED_IMAGE:{len(value)}chars]"
            return "[REDACTED_IMAGE]"
        if any(marker == lower_key or lower_key.endswith(f"_{marker}") for marker in _EMAIL_KEY_MARKERS):
            if isinstance(value, str):
                return f"[EMAIL_HASH:{hash_user_email(value)}]"
            return "[REDACTED_EMAIL]"

    if isinstance(value, (bytes, bytearray)):
        return f"[REDACTED_BYTES:{len(value)}bytes]"
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, dict):
        return {
            str(k): sanitize_value(v, key_name=str(k), _depth=_depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [sanitize_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_string(str(value))


class CloudLoggingJsonFormatter(logging.Formatter):
    """Formats Python log records into single-line JSON compatible with Google Cloud Logging."""

    def __init__(self, project_id: str | None = None) -> None:
        super().__init__()
        self.project_id = project_id or os.getenv("GOOGLE_CLOUD_PROJECT", "")

    def format(self, record: logging.LogRecord) -> str:
        correlation_id = getattr(record, "correlation_id", None) or correlation_id_var.get() or "none"
        user_hash = getattr(record, "user_hash", None) or user_hash_var.get() or "anonymous"
        component = getattr(record, "component", "adk_backend")
        action = getattr(record, "action", record.name)
        duration_ms = getattr(record, "duration_ms", None)
        status = getattr(record, "status", "error" if record.levelno >= logging.ERROR else "ok")
        raw_metadata = getattr(record, "metadata", None)

        payload: dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "severity": _SEVERITY_MAP.get(record.levelname, "DEFAULT"),
            "component": component,
            "user_hash": user_hash,
            "action": action,
            "correlation_id": correlation_id,
            "status": status,
            "message": redact_string(record.getMessage()),
            "logger": record.name,
        }

        if duration_ms is not None:
            payload["duration_ms"] = int(duration_ms)

        if raw_metadata is not None:
            payload["metadata"] = sanitize_value(raw_metadata)

        trace_id = cloud_trace_var.get()
        if trace_id and self.project_id:
            payload["logging.googleapis.com/trace"] = f"projects/{self.project_id}/traces/{trace_id}"

        if record.exc_info:
            payload["traceback"] = redact_string(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(level: str | None = None) -> logging.Logger:
    """Configure root logging to emit structured Cloud Logging JSON to stdout."""
    log_level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level, logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CloudLoggingJsonFormatter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for noisy in ("uvicorn.access", "httpx", "httpcore", "google.auth.transport.requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return logging.getLogger("sandowos")


def log_event(
    logger: logging.Logger,
    *,
    level: str = "INFO",
    action: str,
    message: str,
    status: str = "ok",
    duration_ms: int | None = None,
    metadata: dict[str, Any] | None = None,
    component: str = "adk_backend",
    user_hash: str | None = None,
    correlation_id: str | None = None,
    exc_info: Any = None,
) -> dict[str, Any]:
    """Emit a structured log record and return the canonical Logs-tab row dictionary."""
    lvl = level.upper()
    log_method = getattr(logger, lvl.lower(), logger.info)
    resolved_cid = correlation_id or correlation_id_var.get() or get_or_create_correlation_id()
    resolved_user_hash = user_hash or user_hash_var.get() or "anonymous"
    sanitized_meta = sanitize_value(metadata or {})
    sanitized_msg = redact_string(message)

    log_method(
        sanitized_msg,
        exc_info=exc_info,
        extra={
            "component": component,
            "user_hash": resolved_user_hash,
            "action": action,
            "correlation_id": resolved_cid,
            "duration_ms": duration_ms,
            "status": status,
            "metadata": sanitized_meta,
        },
    )

    return build_sheet_log_entry(
        level=lvl,
        component=component,
        user_hash=resolved_user_hash,
        action=action,
        correlation_id=resolved_cid,
        duration_ms=duration_ms,
        status=status,
        message=sanitized_msg,
        metadata=sanitized_meta,
    )


def build_sheet_log_entry(
    *,
    level: str,
    component: str,
    user_hash: str,
    action: str,
    correlation_id: str,
    status: str,
    message: str,
    duration_ms: int | None = None,
    metadata: dict[str, Any] | None = None,
    timestamp_iso: str | None = None,
) -> dict[str, Any]:
    """Build a redacted dictionary conforming exactly to the `Logs` Google Sheet tab schema."""
    return {
        "timestamp_iso": timestamp_iso or utc_now_iso(),
        "level": level.upper(),
        "component": component,
        "user_hash": user_hash or "anonymous",
        "action": redact_string(action),
        "correlation_id": correlation_id,
        "duration_ms": int(duration_ms) if duration_ms is not None else 0,
        "status": status,
        "message": redact_string(message),
        "metadata_json": json.dumps(sanitize_value(metadata or {}), ensure_ascii=False, separators=(",", ":")),
    }


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """FastAPI/Starlette middleware for correlation ID propagation and safe structured request logs."""

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._logger = logging.getLogger("sandowos.http")

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        incoming_cid = request.headers.get("X-Correlation-ID") or request.headers.get("X-Request-ID")
        correlation_id = get_or_create_correlation_id(incoming_cid)

        trace_header = request.headers.get("X-Cloud-Trace-Context", "")
        trace_id = trace_header.split("/")[0].strip() if trace_header else ""

        cid_token = correlation_id_var.set(correlation_id)
        user_token = user_hash_var.set("anonymous")
        trace_token = cloud_trace_var.set(trace_id)

        request.state.correlation_id = correlation_id
        started_at = time.perf_counter()

        try:
            response = await call_next(request)
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            response.headers["X-Correlation-ID"] = correlation_id

            status_label = "ok" if response.status_code < 400 else "error"
            level = "INFO" if response.status_code < 400 else ("WARNING" if response.status_code < 500 else "ERROR")

            log_event(
                self._logger,
                level=level,
                action="http.request",
                message=f"{request.method} {request.url.path} -> {response.status_code}",
                status=status_label,
                duration_ms=duration_ms,
                metadata={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "content_length": request.headers.get("content-length"),
                },
            )
            return response
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            log_event(
                self._logger,
                level="ERROR",
                action="http.request.exception",
                message=f"Unhandled error on {request.method} {request.url.path}: {type(exc).__name__}",
                status="error",
                duration_ms=duration_ms,
                metadata={"method": request.method, "path": request.url.path},
                exc_info=True,
            )
            raise
        finally:
            correlation_id_var.reset(cid_token)
            user_hash_var.reset(user_token)
            cloud_trace_var.reset(trace_token)
