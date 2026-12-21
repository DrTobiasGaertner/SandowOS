"""FastAPI endpoint validation, auth, timeout, exception, and mocked ADK agent tests."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.auth import compute_app_signature
from app.main import app, get_agent_service
from app.tools.sandow_ratios import SANDOW_DISCLAIMER

SAMPLE_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9").decode("ascii")


class MockSandowAgentService:
    """Deterministic in-memory mock replacing live Gemini ADK Runner calls during unit tests."""

    def __init__(self, *, mode: str = "normal") -> None:
        self.mode = mode
        self.calls: list[dict[str, Any]] = []
        self._intake_states: dict[tuple[str, str], dict[str, Any]] = {}

    def get_intake_state(self, user_hash: str, session_id: str) -> dict[str, Any]:
        return dict(self._intake_states.get((user_hash, session_id), {}))

    def set_intake_state(self, user_hash: str, session_id: str, state: dict[str, Any]) -> None:
        self._intake_states[(user_hash, session_id)] = dict(state)

    async def run_agent(
        self,
        *,
        agent_key: str,
        user_hash: str,
        prompt_text: str,
        session_id: str | None = None,
        image_bytes: bytes | None = None,
        mime_type: str = "image/jpeg",
        session_state: dict[str, Any] | None = None,
    ) -> tuple[str, str, str]:
        self.calls.append(
            {
                "agent_key": agent_key,
                "user_hash": user_hash,
                "session_id": session_id,
                "has_image": image_bytes is not None,
                "mime_type": mime_type,
            }
        )

        if self.mode == "timeout":
            await asyncio.sleep(5.0)
        if self.mode == "crash":
            raise RuntimeError("Simulated upstream LLM failure with secret email leak@example.com")

        sid = session_id or f"{agent_key}-mock-session"

        if agent_key == "intake_agent":
            if "Turn 1" in prompt_text:
                reply = {
                    "assistant_reply": "Great goal! Next, please share your height, weight, wrist, chest, waist, and weekly schedule.",
                    "extracted_fields": {"goal": "gain_visual_muscle"},
                    "is_complete": False,
                    "training_plan": None,
                }
            else:
                reply = {
                    "assistant_reply": "All intake data collected! Here is your Sandow-calibrated quarterly plan.",
                    "extracted_fields": {
                        "goal": "gain_visual_muscle",
                        "height_cm": 180.0,
                        "weight_kg": 80.0,
                        "wrist_cm": 17.5,
                        "chest_cm": 106.0,
                        "waist_cm": 81.0,
                        "calf_cm": 34.0,
                        "hours_per_week": 4.5,
                        "days_per_week": 4,
                        "equipment": "full_gym",
                        "isolation_machines": ["standing_calf_raise", "cable_crossover"],
                        "compound_lifts": ["bench_press", "back_squat", "deadlift", "overhead_press"],
                    },
                    "is_complete": True,
                    "training_plan": [
                        {
                            "day_name": "Day 1 — Upper Symmetry",
                            "exercise_name": "Barbell Bench Press",
                            "category": "compound",
                            "target_muscles_csv": "chest,shoulders,triceps",
                            "sets": 4,
                            "reps_range": "6-8",
                            "rest_seconds": 150,
                            "notes": "Focus on chest thickness.",
                        },
                        {
                            "day_name": "Day 2 — Lower & Calves",
                            "exercise_name": "Standing Calf Raise",
                            "category": "isolation",
                            "target_muscles_csv": "calves",
                            "sets": 4,
                            "reps_range": "12-15",
                            "rest_seconds": 75,
                            "notes": "Targets Sandow lagging calves.",
                        },
                    ],
                }
            return sid, agent_key, json.dumps(reply)

        if agent_key == "sandow_vision_agent":
            reply = {
                "visual_assessment_md": "Balanced upper frame with opportunity to widen lateral delts and build calf fullness.",
                "symmetry_observations": [
                    "Solid shoulder-to-waist taper.",
                    "Calves appear slightly underdeveloped relative to thigh sweep.",
                ],
                "posture_cues": ["Maintain neutral ribcage stack during overhead pressing."],
                "lagging_areas": ["calves"],
                "recommended_focus_muscles": ["calves", "shoulders"],
                "confidence": 0.81,
                "disclaimer": SANDOW_DISCLAIMER,
            }
            return sid, agent_key, json.dumps(reply)

        if agent_key == "nutrition_agent":
            reply = {
                "description": "Grilled chicken breast with jasmine rice and broccoli",
                "detected_items": [
                    {
                        "name": "Grilled chicken breast",
                        "portion": "200g cooked",
                        "calories": 330.0,
                        "protein_g": 62.0,
                        "carbs_g": 0.0,
                        "fat_g": 7.2,
                        "fiber_g": 0.0,
                    },
                    {
                        "name": "Jasmine rice",
                        "portion": "200g cooked",
                        "calories": 260.0,
                        "protein_g": 5.0,
                        "carbs_g": 56.0,
                        "fat_g": 0.6,
                        "fiber_g": 0.8,
                    },
                ],
                "total_calories": 590.0,
                "protein_g": 67.0,
                "carbs_g": 56.0,
                "fat_g": 7.8,
                "fiber_g": 4.2,
                "confidence": 0.86,
                "assumptions": ["Assumed lean skinless chicken breast cooked with minimal oil."],
            }
            return sid, agent_key, json.dumps(reply)

        if agent_key == "analytics_agent":
            reply = {
                "short_term": {
                    "horizon_label": "short_term",
                    "window_description": "Last 14 days (2-4 weeks)",
                    "status": "on_track",
                    "summary_md": "Strong training consistency over the last 14 days.",
                    "highlights": ["Bench e1RM +3.3kg", "Protein averaged 172g/day"],
                },
                "mid_term": {
                    "horizon_label": "mid_term",
                    "window_description": "Last 90 days (1-3 months)",
                    "status": "needs_adjustment",
                    "summary_md": "Upper body progressing well; calf volume lags Sandow targets.",
                    "highlights": ["4 sessions/week adherence"],
                },
                "long_term": {
                    "horizon_label": "long_term",
                    "window_description": "3-12 months overall trajectory",
                    "status": "on_track",
                    "summary_md": "Steady lean mass gain with stable waist circumference.",
                    "highlights": ["Weight +1.2kg, waist -0.5cm"],
                },
                "key_trends": ["Bench Press e1RM trending upward"],
                "plateau_warnings": ["Overhead press flat over last 2 weeks"],
                "next_week_adjustments": ["Add 2 sets of standing calf raises on lower days"],
                "action_items": [
                    {
                        "priority": "high",
                        "category": "training",
                        "title": "Prioritize lagging calves",
                        "action": "Perform 4x12-15 standing calf raises twice weekly.",
                        "rationale": "Calves are ranked #1 lagging area in Sandow ratios.",
                    },
                    {
                        "priority": "medium",
                        "category": "nutrition",
                        "title": "Maintain 170g+ daily protein",
                        "action": "Keep post-workout shake on training days.",
                        "rationale": "Supports visual muscle gain target.",
                    },
                    {
                        "priority": "low",
                        "category": "measurements",
                        "title": "Log next monthly waist & chest check-in",
                        "action": "Measure fasted next Sunday morning.",
                        "rationale": "Keeps V-taper trend accurate.",
                    },
                ],
            }
            return sid, agent_key, json.dumps(reply)

        return sid, agent_key, json.dumps({"reply": "ok"})


@pytest.fixture()
def mock_service() -> MockSandowAgentService:
    return MockSandowAgentService()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, mock_service: MockSandowAgentService):
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("AUTH_MODE", "app_signature")
    monkeypatch.setenv("APP_SHARED_SECRET", "test-shared-secret-key")
    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "5")
    app.dependency_overrides[get_agent_service] = lambda: mock_service
    with TestClient(app, raise_server_exceptions=False) as tc:
        yield tc
    app.dependency_overrides.clear()


def _signed_headers(method: str, path: str, email: str = "athlete@example.com", cid: str = "cid-api-001") -> dict[str, str]:
    ts = str(int(time.time()))
    sig = compute_app_signature(
        secret="test-shared-secret-key",
        timestamp=ts,
        method=method,
        path=path,
        user_email=email,
    )
    return {
        "X-App-Signature": sig,
        "X-App-Timestamp": ts,
        "X-User-Email": email,
        "X-Correlation-ID": cid,
    }


def test_health_endpoint(client: TestClient):
    resp = client.get("/health", headers={"X-Correlation-ID": "cid-health-1"})
    assert resp.status_code == 200
    assert resp.headers["X-Correlation-ID"] == "cid-health-1"
    data = resp.json()
    assert data["status"] == "ok"
    assert data["models"]["fast_multimodal"] == "gemini-3.5-flash"
    assert data["models"]["deep_analytics"] == "gemini-3.5-pro"


def test_auth_app_signature_rejects_missing_and_invalid(client: TestClient):
    # Missing credentials
    resp = client.post("/v1/nutrition/estimate", json={"meal_type": "lunch", "text_description": "oats"})
    assert resp.status_code == 401

    # Invalid signature
    resp2 = client.post(
        "/v1/nutrition/estimate",
        json={"meal_type": "lunch", "text_description": "oats"},
        headers={"X-App-Signature": "wrong-secret"},
    )
    assert resp2.status_code == 401

    # Expired HMAC timestamp
    old_ts = str(int(time.time()) - 9999)
    sig = compute_app_signature(
        secret="test-shared-secret-key",
        timestamp=old_ts,
        method="POST",
        path="/v1/nutrition/estimate",
        user_email="athlete@example.com",
    )
    resp3 = client.post(
        "/v1/nutrition/estimate",
        json={"meal_type": "lunch", "text_description": "oats"},
        headers={"X-App-Signature": sig, "X-App-Timestamp": old_ts, "X-User-Email": "athlete@example.com"},
    )
    assert resp3.status_code == 401


def test_auth_google_id_token_mode(monkeypatch: pytest.MonkeyPatch, mock_service: MockSandowAgentService):
    monkeypatch.setenv("AUTH_MODE", "google_id_token")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_IDS", "client-123.apps.googleusercontent.com")
    app.dependency_overrides[get_agent_service] = lambda: mock_service

    fake_claims = {
        "iss": "https://accounts.google.com",
        "sub": "google-sub-42",
        "email": "sandow@example.com",
        "email_verified": True,
        "name": "Eugen Sandow",
    }

    with TestClient(app) as tc:
        with patch("app.auth.id_token.verify_oauth2_token", return_value=fake_claims):
            resp = tc.post(
                "/v1/nutrition/estimate",
                json={"meal_type": "dinner", "text_description": "grilled chicken and rice"},
                headers={"Authorization": "Bearer fake-google-oidc-jwt"},
            )
            assert resp.status_code == 200
            assert resp.json()["total_calories"] == 590.0

        with patch("app.auth.id_token.verify_oauth2_token", side_effect=ValueError("bad sig")):
            resp_bad = tc.post(
                "/v1/nutrition/estimate",
                json={"meal_type": "dinner", "text_description": "oats"},
                headers={"Authorization": "Bearer invalid-jwt"},
            )
            assert resp_bad.status_code == 401

    app.dependency_overrides.clear()


def test_intake_chat_stateful_progression_and_completion(client: TestClient):
    path = "/v1/intake/chat"
    headers = _signed_headers("POST", path, cid="cid-intake-1")

    # Turn 1: partial collection
    r1 = client.post(
        path,
        json={"session_id": "sess-101", "message": "Turn 1: I want to gain visual muscle."},
        headers=headers,
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["correlation_id"] == "cid-intake-1"
    assert d1["is_complete"] is False
    assert d1["collected_state"]["goal"] == "gain_visual_muscle"
    assert "wrist_cm" in d1["missing_fields"]
    assert d1["training_plan"] is None

    # Turn 2: remaining fields collected -> complete + quarterly training plan generated
    r2 = client.post(
        path,
        json={"session_id": "sess-101", "message": "Turn 2: 180cm, 80kg, wrist 17.5cm, full gym, 4 days 4.5h/wk"},
        headers=_signed_headers("POST", path, cid="cid-intake-2"),
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["is_complete"] is True
    assert d2["missing_fields"] == []
    assert d2["sandow_report"] is not None
    assert len(d2["training_plan"]) == 2
    assert d2["training_plan"][0]["category"] == "compound"
    assert d2["plan_id"] is not None


def test_intake_chat_rejects_extra_fields_and_empty_message(client: TestClient):
    path = "/v1/intake/chat"
    headers = _signed_headers("POST", path)
    resp = client.post(path, json={"message": "", "unknown_field": 123}, headers=headers)
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "validation_error"
    assert "correlation_id" in body


def test_sandow_assess_measurements_only_and_with_photo(client: TestClient, mock_service: MockSandowAgentService):
    path = "/v1/intake/sandow-assess"

    # Measurements only (no photo -> deterministic table, no vision call required)
    r1 = client.post(
        path,
        json={
            "height_cm": 180.0,
            "weight_kg": 80.0,
            "wrist_cm": 17.5,
            "measurements": {"chest_cm": 106.0, "waist_cm": 81.0, "calf_cm": 33.0},
        },
        headers=_signed_headers("POST", path),
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert len(d1["comparison_table"]) == 8
    assert "calves" in d1["lagging_areas"]
    assert "calves" in d1["recommended_focus_muscles"]
    assert d1["disclaimer"] == SANDOW_DISCLAIMER
    assert len(mock_service.calls) == 0

    # With base64 photo -> invokes multimodal sandow_vision_agent
    r2 = client.post(
        path,
        json={
            "image_base64": SAMPLE_JPEG_B64,
            "mime_type": "image/jpeg",
            "wrist_cm": 17.5,
            "measurements": {"chest_cm": 106.0, "waist_cm": 81.0, "calf_cm": 33.0},
        },
        headers=_signed_headers("POST", path),
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert len(mock_service.calls) == 1
    assert mock_service.calls[0]["has_image"] is True
    assert "shoulders" in d2["recommended_focus_muscles"]
    assert len(d2["posture_cues"]) >= 1
    assert "aesthetic" in d2["disclaimer"].lower()


def test_sandow_assess_validation_errors(client: TestClient):
    path = "/v1/intake/sandow-assess"
    headers = _signed_headers("POST", path)

    # Neither photo nor measurements
    r1 = client.post(path, json={}, headers=headers)
    assert r1.status_code == 422

    # Unsupported mime type
    r2 = client.post(
        path,
        json={"image_base64": SAMPLE_JPEG_B64, "mime_type": "image/gif"},
        headers=headers,
    )
    assert r2.status_code == 422


def test_nutrition_estimate_text_photo_and_validation(client: TestClient):
    path = "/v1/nutrition/estimate"

    # Text only
    r1 = client.post(
        path,
        json={"meal_type": "lunch", "text_description": "200g chicken breast and jasmine rice"},
        headers=_signed_headers("POST", path),
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["input_mode"] == "text"
    assert d1["total_calories"] == 590.0
    assert d1["protein_g"] == 67.0
    assert len(d1["detected_items"]) == 2
    assert len(d1["assumptions"]) >= 1

    # Photo + text
    r2 = client.post(
        path,
        json={
            "meal_type": "dinner",
            "text_description": "post workout bowl",
            "image_base64": SAMPLE_JPEG_B64,
            "mime_type": "image/jpeg",
        },
        headers=_signed_headers("POST", path),
    )
    assert r2.status_code == 200
    assert r2.json()["input_mode"] == "photo"

    # Neither text nor photo -> 422
    r3 = client.post(path, json={"meal_type": "snack"}, headers=_signed_headers("POST", path))
    assert r3.status_code == 422


def test_analytics_assess_multi_horizon_and_e1rm_metrics(client: TestClient):
    path = "/v1/analytics/assess"
    payload = {
        "current_goal": "gain_visual_muscle",
        "lifts_summary": {
            "lift_logs": [
                {
                    "timestamp_iso": "2026-11-01T10:00:00Z",
                    "session_id": "s1",
                    "exercise_name": "Bench Press",
                    "muscle_group_primary": "chest",
                    "muscle_groups_secondary_csv": "triceps,shoulders",
                    "reps": 8,
                    "weight_kg": 80.0,
                    "rpe": 8.0,
                },
                {
                    "timestamp_iso": "2026-12-15T10:00:00Z",
                    "session_id": "s2",
                    "exercise_name": "Bench Press",
                    "muscle_group_primary": "chest",
                    "muscle_groups_secondary_csv": "triceps,shoulders",
                    "reps": 8,
                    "weight_kg": 85.0,
                    "rpe": 8.5,
                },
            ]
        },
        "nutrition_summary": {"avg_daily_calories": 2750, "avg_daily_protein_g": 172},
        "measurements_history": [
            {"date_iso": "2026-10-01", "weight_kg": 79.0, "waist_cm": 81.5, "chest_cm": 105.0},
            {"date_iso": "2026-12-15", "weight_kg": 80.2, "waist_cm": 81.0, "chest_cm": 106.4},
        ],
    }

    resp = client.post(path, json=payload, headers=_signed_headers("POST", path))
    assert resp.status_code == 200
    data = resp.json()
    assert data["short_term"]["horizon_label"] == "short_term"
    assert data["mid_term"]["horizon_label"] == "mid_term"
    assert data["long_term"]["horizon_label"] == "long_term"
    assert len(data["action_items"]) == 3
    assert len(data["plateau_warnings"]) >= 1
    assert len(data["next_week_adjustments"]) >= 1

    # Verify deterministic e1RM computation and measurement deltas
    bench_trend = data["metrics"]["training"]["e1rm_trends"]["Bench Press"]
    assert bench_trend["delta_kg"] > 0
    assert data["metrics"]["measurements"]["deltas"]["weight_kg_delta"] == 1.2


def test_logs_ingest_endpoint(client: TestClient):
    path = "/v1/logs/ingest"
    payload = {
        "entries": [
            {
                "level": "INFO",
                "component": "apps_script",
                "action": "app.bootstrap",
                "duration_ms": 210,
                "status": "ok",
                "message": "Bootstrapped session for athlete@example.com",
                "metadata": {"token": "do-not-log", "sheet_created": True},
            },
            {
                "level": "WARNING",
                "component": "apps_script",
                "action": "vision.upload",
                "duration_ms": 50,
                "status": "ok",
                "message": "Compressed check-in image",
                "metadata": {"image_base64": "A" * 300},
            },
        ]
    }
    resp = client.post(path, json=payload, headers=_signed_headers("POST", path, cid="cid-logs-1"))
    assert resp.status_code == 200
    data = resp.json()
    assert data["accepted"] == 2
    assert data["correlation_id"] == "cid-logs-1"
    assert data["mirrored_to_central_sheet"] is False


def test_timeout_handler_returns_504(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_MODE", "app_signature")
    monkeypatch.setenv("APP_SHARED_SECRET", "test-shared-secret-key")
    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "1")
    app.dependency_overrides[get_agent_service] = lambda: MockSandowAgentService(mode="timeout")

    # Override helper directly to avoid waiting 1 full second
    with patch("app.main.get_request_timeout_seconds", return_value=0.05):
        with TestClient(app, raise_server_exceptions=False) as tc:
            path = "/v1/nutrition/estimate"
            resp = tc.post(
                path,
                json={"meal_type": "lunch", "text_description": "salad"},
                headers=_signed_headers("POST", path, cid="cid-timeout-1"),
            )
            assert resp.status_code == 504
            body = resp.json()
            assert body["correlation_id"] == "cid-timeout-1"
            assert body["code"] == "http_504"

    app.dependency_overrides.clear()


def test_unhandled_exception_returns_clean_500_json_and_logs_redacted_traceback(
    monkeypatch: pytest.MonkeyPatch,
):
    import io
    import logging
    from app.logging_utils import CloudLoggingJsonFormatter

    monkeypatch.setenv("AUTH_MODE", "app_signature")
    monkeypatch.setenv("APP_SHARED_SECRET", "test-shared-secret-key")
    app.dependency_overrides[get_agent_service] = lambda: MockSandowAgentService(mode="crash")

    buf = io.StringIO()
    capture_handler = logging.StreamHandler(buf)
    capture_handler.setFormatter(CloudLoggingJsonFormatter())
    root_logger = logging.getLogger()
    root_logger.addHandler(capture_handler)
    try:
        with TestClient(app, raise_server_exceptions=False) as tc:
            path = "/v1/nutrition/estimate"
            resp = tc.post(
                path,
                json={"meal_type": "lunch", "text_description": "steak"},
                headers=_signed_headers("POST", path, cid="cid-crash-1"),
            )
            assert resp.status_code == 500
            body = resp.json()
            assert body == {
                "error": "An internal server error occurred.",
                "code": "internal_error",
                "correlation_id": "cid-crash-1",
            }
            assert resp.headers["X-Correlation-ID"] == "cid-crash-1"
    finally:
        root_logger.removeHandler(capture_handler)
        app.dependency_overrides.clear()

    emitted_logs = buf.getvalue()
    assert "cid-crash-1" in emitted_logs
    assert '"traceback":' in emitted_logs
    assert "leak@example.com" not in emitted_logs
