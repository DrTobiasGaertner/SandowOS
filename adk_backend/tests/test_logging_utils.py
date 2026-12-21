"""Unit tests for Cloud Logging JSON formatting, correlation propagation, and PII/secret redaction."""

from __future__ import annotations

import io
import json
import logging

from app.logging_utils import (
    CloudLoggingJsonFormatter,
    build_sheet_log_entry,
    correlation_id_var,
    hash_user_email,
    redact_string,
    sanitize_value,
    user_hash_var,
)
from app.tools.sheet_schemas import TabName, dict_to_row, validate_row_dict


def test_email_hashing_is_deterministic_and_non_pii():
    h1 = hash_user_email("Eugen.Sandow@Example.com", salt="unit-salt")
    h2 = hash_user_email("  eugen.sandow@example.com ", salt="unit-salt")
    assert h1 == h2
    assert len(h1) == 16
    assert "eugen" not in h1
    assert hash_user_email("") == "anonymous"


def test_redaction_strips_tokens_signatures_emails_and_base64_images():
    fake_jwt = (
        "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwiZW1haWwiOiJ1c2VyQGV4YW1wbGUuY29tIn0."
        "signaturePartXYZ123456"
    )
    fake_b64 = "Q" * 280
    fake_data_uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAUA" + "R" * 100

    dirty = {
        "email": "athlete@example.com",
        "Authorization": f"Bearer {fake_jwt}",
        "X-App-Signature": "sha256=deadbeef123456",
        "image_base64": fake_b64,
        "photo_drive_file_id": "1AbCdEfGhIjKlMnOpQrStUv",
        "nested": {
            "raw_note": f"athlete@example.com uploaded {fake_data_uri} with {fake_jwt} blob={fake_b64}"
        },
    }

    cleaned = sanitize_value(dirty)
    serialized = json.dumps(cleaned)

    assert "athlete@example.com" not in serialized
    assert fake_jwt not in serialized
    assert "deadbeef123456" not in serialized
    assert fake_b64 not in serialized
    assert "iVBORw0KGgo" not in serialized
    # Drive file ID metadata (non-base64) should stay usable for debugging
    assert cleaned["photo_drive_file_id"] == "1AbCdEfGhIjKlMnOpQrStUv"


def test_cloud_logging_json_formatter_emits_structured_json():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(CloudLoggingJsonFormatter(project_id="sandow-prod"))

    test_logger = logging.getLogger("sandowos.test_formatter")
    test_logger.handlers = [handler]
    test_logger.setLevel(logging.INFO)
    test_logger.propagate = False

    cid_tok = correlation_id_var.set("cid-test-999")
    uh_tok = user_hash_var.set("abcdef1234567890")
    try:
        test_logger.info(
            "User test@example.com sent Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdef1234567890",
            extra={
                "action": "test.action",
                "duration_ms": 42,
                "metadata": {"image_base64": "Z" * 300},
            },
        )
    finally:
        correlation_id_var.reset(cid_tok)
        user_hash_var.reset(uh_tok)

    raw_line = stream.getvalue().strip()
    parsed = json.loads(raw_line)
    assert parsed["severity"] == "INFO"
    assert parsed["correlation_id"] == "cid-test-999"
    assert parsed["user_hash"] == "abcdef1234567890"
    assert parsed["duration_ms"] == 42
    assert "test@example.com" not in raw_line
    assert "eyJhbGciOiJIUzI1NiJ9" not in raw_line
    assert "ZZZZZZZZZZ" not in raw_line


def test_build_sheet_log_entry_conforms_to_logs_tab_schema():
    row = build_sheet_log_entry(
        level="INFO",
        component="apps_script",
        user_hash="0123456789abcdef",
        action="intake.chat",
        correlation_id="cid-123",
        duration_ms=125,
        status="ok",
        message=redact_string("Completed turn for user@example.com"),
        metadata={"token": "super-secret"},
    )
    assert validate_row_dict(TabName.LOGS, row) == []
    assert len(dict_to_row(TabName.LOGS, row)) == 10
    assert "user@example.com" not in row["message"]
    assert "super-secret" not in row["metadata_json"]
