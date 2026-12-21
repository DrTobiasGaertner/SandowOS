#!/usr/bin/env python3
"""End-to-end smoke test suite for the SandowOS Python ADK FastAPI backend.

Validates HTTP status codes, X-Correlation-ID echo headers, and strict Pydantic v2
response schemas across all 5 core routes:
  1. GET  /health
  2. POST /v1/intake/chat
  3. POST /v1/intake/sandow-assess
  4. POST /v1/nutrition/estimate
  5. POST /v1/analytics/assess

Usage (Live Cloud Run / Local Server):
  python3 verify_backend.py --base-url https://sandow-os-adk-xxxx-uc.a.run.app --api-key "$ADK_API_KEY"
  python3 verify_backend.py --base-url http://localhost:8080 --id-token "$GOOGLE_ID_TOKEN"

Usage (Offline In-Process Mocked ASGI Self-Test for CI):
  python3 verify_backend.py --in-process-mock
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

# Ensure `adk_backend` root is importable regardless of current working directory
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth import compute_app_signature
from app.models import (
    AnalyticsAssessResponse,
    IntakeChatResponse,
    NutritionEstimateResponse,
    SandowAssessmentResponse,
)

# Minimal valid 1x1 white JPEG image (for multimodal smoke-test payloads)
MINIMAL_JPEG_B64 = base64.b64encode(
    bytes.fromhex(
        "ffd8ffe000104a46494600010101004800480000"
        "ffdb004300030202030202030303030403030405"
        "0805050404050a070706080c0a0c0c0b0a0b0b0d"
        "0e12100d0e110e0b0b1016101113141515150c0f"
        "171816141812141514ffc0000b08000100010101"
        "1100ffc400140001000000000000000000000000"
        "00000009ffc40014100100000000000000000000"
        "000000000000ffda0008010100003f00d2cf20ffd9"
    )
).decode("ascii")


@dataclass
class CheckResult:
    name: str
    method: str
    path: str
    passed: bool
    status_code: int | None
    duration_ms: int
    correlation_id: str
    summary: str


def build_auth_headers(
    *,
    method: str,
    path: str,
    correlation_id: str,
    api_key: str | None,
    id_token: str | None,
    user_email: str,
    require_auth: bool = True,
) -> dict[str, str]:
    headers: dict[str, str] = {"X-Correlation-ID": correlation_id}
    if not require_auth:
        return headers

    if id_token:
        headers["Authorization"] = f"Bearer {id_token}"
    if api_key:
        ts = str(int(time.time()))
        headers["X-App-Timestamp"] = ts
        headers["X-User-Email"] = user_email
        headers["X-User-Id"] = "smoke-test-user"
        headers["X-App-Signature"] = compute_app_signature(
            secret=api_key,
            timestamp=ts,
            method=method,
            path=path,
            user_email=user_email,
        )
    elif not id_token:
        # Allows AUTH_MODE=dev_bypass on local dev servers
        headers["X-User-Email"] = user_email
    return headers


def _create_in_process_mock_client() -> tuple[httpx.Client, str, Any]:
    """Build an in-process FastAPI client with mocked ADK responses for offline CI verification."""
    from app.main import app, get_agent_service
    from app.tools.sandow_ratios import SANDOW_DISCLAIMER

    class _SmokeMockAgentService:
        def __init__(self) -> None:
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
            sid = session_id or f"{agent_key}-smoke"
            if agent_key == "intake_agent":
                reply = {
                    "assistant_reply": "Quarterly intake complete! Your Sandow-calibrated training plan is ready.",
                    "extracted_fields": {
                        "goal": "gain_visual_muscle",
                        "height_cm": 180.0,
                        "weight_kg": 80.0,
                        "wrist_cm": 17.5,
                        "chest_cm": 106.0,
                        "waist_cm": 81.0,
                        "calf_cm": 35.0,
                        "hours_per_week": 4.5,
                        "days_per_week": 4,
                        "equipment": "full_gym",
                        "isolation_machines": ["standing_calf_raise", "cable_crossover"],
                        "compound_lifts": ["bench_press", "back_squat", "pull_up"],
                    },
                    "is_complete": True,
                    "training_plan": [
                        {
                            "day_name": "Day 1 — Upper Symmetry",
                            "exercise_name": "Incline Dumbbell Press",
                            "category": "compound",
                            "target_muscles_csv": "chest,shoulders,triceps",
                            "sets": 4,
                            "reps_range": "8-10",
                            "rest_seconds": 120,
                            "notes": "Upper chest fullness.",
                        },
                        {
                            "day_name": "Day 2 — Lower & Calves",
                            "exercise_name": "Standing Calf Raise",
                            "category": "isolation",
                            "target_muscles_csv": "calves",
                            "sets": 4,
                            "reps_range": "12-15",
                            "rest_seconds": 75,
                            "notes": "Sandow priority focus.",
                        },
                    ],
                }
                return sid, agent_key, json.dumps(reply)

            if agent_key == "sandow_vision_agent":
                reply = {
                    "visual_assessment_md": "Balanced classical upper frame with room to build calf and lateral delt fullness.",
                    "symmetry_observations": ["Good shoulder-to-waist taper."],
                    "posture_cues": ["Keep ribcage stacked over pelvis."],
                    "lagging_areas": ["calves"],
                    "recommended_focus_muscles": ["calves", "shoulders"],
                    "confidence": 0.82,
                    "disclaimer": SANDOW_DISCLAIMER,
                }
                return sid, agent_key, json.dumps(reply)

            if agent_key == "nutrition_agent":
                reply = {
                    "description": "Grilled chicken breast, basmati rice, and olive oil",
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
                            "name": "Cooked basmati rice",
                            "portion": "150g cooked",
                            "calories": 195.0,
                            "protein_g": 4.0,
                            "carbs_g": 42.0,
                            "fat_g": 0.4,
                            "fiber_g": 0.6,
                        },
                        {
                            "name": "Extra virgin olive oil",
                            "portion": "1 tbsp (14g)",
                            "calories": 119.0,
                            "protein_g": 0.0,
                            "carbs_g": 0.0,
                            "fat_g": 13.5,
                            "fiber_g": 0.0,
                        },
                    ],
                    "total_calories": 644.0,
                    "protein_g": 66.0,
                    "carbs_g": 42.0,
                    "fat_g": 21.1,
                    "fiber_g": 0.6,
                    "confidence": 0.89,
                    "assumptions": ["Assumed skinless chicken breast and 1 tbsp olive oil."],
                }
                return sid, agent_key, json.dumps(reply)

            if agent_key == "analytics_agent":
                reply = {
                    "short_term": {
                        "horizon_label": "short_term",
                        "window_description": "Last 14 days (2-4 weeks)",
                        "status": "on_track",
                        "summary_md": "Consistent training volume and protein intake over the last 14 days.",
                        "highlights": ["Bench e1RM +3.2kg", "Avg protein 170g/day"],
                    },
                    "mid_term": {
                        "horizon_label": "mid_term",
                        "window_description": "Last 90 days (1-3 months)",
                        "status": "needs_adjustment",
                        "summary_md": "Strong upper-body progression; calves need extra weekly sets.",
                        "highlights": ["4 sessions/wk adherence"],
                    },
                    "long_term": {
                        "horizon_label": "long_term",
                        "window_description": "3-12 months overall trajectory",
                        "status": "on_track",
                        "summary_md": "Sustainable lean gain aligned with Sandow proportion goals.",
                        "highlights": ["Weight +1.2kg, waist -0.5cm"],
                    },
                    "key_trends": ["Bench Press e1RM up +4.2%"],
                    "plateau_warnings": [],
                    "next_week_adjustments": ["Add 2 sets of standing calf raises"],
                    "action_items": [
                        {
                            "priority": "high",
                            "category": "training",
                            "title": "Prioritize calves",
                            "action": "Add 2 weekly sets of standing calf raises.",
                            "rationale": "Lagging Sandow ratio.",
                        },
                        {
                            "priority": "medium",
                            "category": "nutrition",
                            "title": "Maintain 170g protein",
                            "action": "Keep post-workout protein meal.",
                            "rationale": "Supports muscle gain goal.",
                        },
                        {
                            "priority": "low",
                            "category": "measurements",
                            "title": "Schedule next check-in",
                            "action": "Log fasted waist & chest next Sunday.",
                            "rationale": "Tracks V-taper trajectory.",
                        },
                    ],
                }
                return sid, agent_key, json.dumps(reply)

            return sid, agent_key, "{}"

    os.environ["ENVIRONMENT"] = "local"
    os.environ["AUTH_MODE"] = "app_signature"
    os.environ["ADK_API_KEY"] = "smoke-mock-api-key"
    os.environ.pop("APP_SHARED_SECRET", None)
    app.dependency_overrides[get_agent_service] = lambda: _SmokeMockAgentService()

    from fastapi.testclient import TestClient

    tc = TestClient(app)
    return tc, "smoke-mock-api-key", app


def run_smoke_suite(
    client: Any,
    *,
    api_key: str | None,
    id_token: str | None,
    user_email: str,
    include_photo: bool,
) -> list[CheckResult]:
    results: list[CheckResult] = []

    def execute_check(
        *,
        name: str,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        require_auth: bool,
        validator: Any,
    ) -> None:
        cid = f"smoke-{uuid.uuid4().hex[:12]}"
        headers = build_auth_headers(
            method=method,
            path=path,
            correlation_id=cid,
            api_key=api_key,
            id_token=id_token,
            user_email=user_email,
            require_auth=require_auth,
        )
        started = time.perf_counter()
        status_code: int | None = None
        try:
            if method == "GET":
                resp = client.get(path, headers=headers)
            else:
                resp = client.post(path, json=payload, headers=headers)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            status_code = resp.status_code

            if status_code != 200:
                results.append(
                    CheckResult(
                        name=name,
                        method=method,
                        path=path,
                        passed=False,
                        status_code=status_code,
                        duration_ms=elapsed_ms,
                        correlation_id=cid,
                        summary=f"Expected HTTP 200, got {status_code}: {resp.text[:240]}",
                    )
                )
                return

            echoed_cid = resp.headers.get("X-Correlation-ID", "")
            if echoed_cid != cid:
                results.append(
                    CheckResult(
                        name=name,
                        method=method,
                        path=path,
                        passed=False,
                        status_code=status_code,
                        duration_ms=elapsed_ms,
                        correlation_id=cid,
                        summary=f"X-Correlation-ID mismatch: sent '{cid}', received '{echoed_cid}'",
                    )
                )
                return

            body = resp.json()
            summary = validator(body, cid)
            results.append(
                CheckResult(
                    name=name,
                    method=method,
                    path=path,
                    passed=True,
                    status_code=status_code,
                    duration_ms=elapsed_ms,
                    correlation_id=cid,
                    summary=summary,
                )
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            results.append(
                CheckResult(
                    name=name,
                    method=method,
                    path=path,
                    passed=False,
                    status_code=status_code,
                    duration_ms=elapsed_ms,
                    correlation_id=cid,
                    summary=f"{type(exc).__name__}: {exc}",
                )
            )

    # 1. GET /health
    def _validate_health(body: dict[str, Any], _cid: str) -> str:
        assert body.get("status") == "ok", f"Unexpected health status: {body}"
        models = body.get("models") or {}
        assert "fast_multimodal" in models and "deep_analytics" in models
        return (
            f"status=ok auth_mode={body.get('auth_mode')} "
            f"fast={models.get('fast_multimodal')} analytics={models.get('deep_analytics')}"
        )

    execute_check(
        name="Health",
        method="GET",
        path="/health",
        payload=None,
        require_auth=False,
        validator=_validate_health,
    )

    # 2. POST /v1/intake/chat
    def _validate_intake_chat(body: dict[str, Any], cid: str) -> str:
        parsed = IntakeChatResponse.model_validate(body)
        assert parsed.correlation_id == cid
        assert parsed.assistant_reply.strip()
        plan_len = len(parsed.training_plan or [])
        return f"is_complete={parsed.is_complete} missing={len(parsed.missing_fields)} plan_exercises={plan_len}"

    execute_check(
        name="Intake Chat",
        method="POST",
        path="/v1/intake/chat",
        payload={
            "message": "Generate my quarterly Sandow-calibrated training plan.",
            "collected_state": {
                "goal": "gain_visual_muscle",
                "height_cm": 180.0,
                "weight_kg": 80.0,
                "wrist_cm": 17.5,
                "chest_cm": 106.0,
                "waist_cm": 81.0,
                "calf_cm": 35.0,
                "hours_per_week": 4.5,
                "days_per_week": 4,
                "equipment": "full_gym",
                "isolation_machines": ["standing_calf_raise", "cable_crossover"],
                "compound_lifts": ["bench_press", "back_squat", "pull_up"],
            },
        },
        require_auth=True,
        validator=_validate_intake_chat,
    )

    # 3. POST /v1/intake/sandow-assess
    def _validate_sandow(body: dict[str, Any], cid: str) -> str:
        parsed = SandowAssessmentResponse.model_validate(body)
        assert parsed.correlation_id == cid
        assert len(parsed.comparison_table) >= 1
        assert parsed.disclaimer
        return (
            f"harmony={parsed.harmony_score} rows={len(parsed.comparison_table)} "
            f"lagging={parsed.lagging_areas[:3]}"
        )

    sandow_payload: dict[str, Any] = {
        "goal": "gain_visual_muscle",
        "height_cm": 180.0,
        "weight_kg": 80.0,
        "wrist_cm": 17.5,
        "measurements": {
            "chest_cm": 106.0,
            "waist_cm": 81.0,
            "bicep_left_cm": 37.5,
            "bicep_right_cm": 38.0,
            "thigh_cm": 58.0,
            "calf_cm": 34.0,
        },
        "pose_note": "Front relaxed check-in",
    }
    if include_photo:
        sandow_payload["image_base64"] = MINIMAL_JPEG_B64
        sandow_payload["mime_type"] = "image/jpeg"

    execute_check(
        name="Sandow Assess",
        method="POST",
        path="/v1/intake/sandow-assess",
        payload=sandow_payload,
        require_auth=True,
        validator=_validate_sandow,
    )

    # 4. POST /v1/nutrition/estimate
    def _validate_nutrition(body: dict[str, Any], cid: str) -> str:
        parsed = NutritionEstimateResponse.model_validate(body)
        assert parsed.correlation_id == cid
        assert parsed.total_calories >= 0
        return (
            f"mode={parsed.input_mode} kcal={parsed.total_calories} "
            f"P={parsed.protein_g}g items={len(parsed.detected_items)} conf={parsed.confidence}"
        )

    nutrition_payload: dict[str, Any] = {
        "meal_type": "lunch",
        "text_description": "200g grilled chicken breast, 150g cooked basmati rice, 1 tbsp olive oil",
        "user_goal": "gain_visual_muscle",
    }
    if include_photo:
        nutrition_payload["image_base64"] = MINIMAL_JPEG_B64
        nutrition_payload["mime_type"] = "image/jpeg"

    execute_check(
        name="Nutrition Estimate",
        method="POST",
        path="/v1/nutrition/estimate",
        payload=nutrition_payload,
        require_auth=True,
        validator=_validate_nutrition,
    )

    # 5. POST /v1/analytics/assess
    def _validate_analytics(body: dict[str, Any], cid: str) -> str:
        parsed = AnalyticsAssessResponse.model_validate(body)
        assert parsed.correlation_id == cid
        assert parsed.short_term.summary_md and parsed.mid_term.summary_md and parsed.long_term.summary_md
        return (
            f"short={parsed.short_term.status} mid={parsed.mid_term.status} "
            f"long={parsed.long_term.status} actions={len(parsed.action_items)}"
        )

    execute_check(
        name="Analytics Assess",
        method="POST",
        path="/v1/analytics/assess",
        payload={
            "current_goal": "gain_visual_muscle",
            "lifts_summary": {
                "lift_logs": [
                    {
                        "timestamp_iso": "2026-11-15T10:00:00Z",
                        "session_id": "smoke-s1",
                        "exercise_name": "Barbell Bench Press",
                        "muscle_group_primary": "chest",
                        "muscle_groups_secondary_csv": "triceps,front_delts",
                        "reps": 8,
                        "weight_kg": 80.0,
                        "rpe": 8.0,
                    },
                    {
                        "timestamp_iso": "2026-12-18T10:00:00Z",
                        "session_id": "smoke-s2",
                        "exercise_name": "Barbell Bench Press",
                        "muscle_group_primary": "chest",
                        "muscle_groups_secondary_csv": "triceps,front_delts",
                        "reps": 8,
                        "weight_kg": 85.0,
                        "rpe": 8.5,
                    },
                ],
                "window_14d": {"sessions_count": 4, "sets_count": 52, "total_volume_kg": 34500},
            },
            "nutrition_summary": {
                "avg_daily_calories": 2650,
                "avg_daily_protein_g": 170.0,
                "last_14d": {"days_logged": 12, "avg_daily_calories": 2680, "avg_daily_protein_g": 172.0},
            },
            "measurements_history": [
                {"date_iso": "2026-10-01", "weight_kg": 79.0, "waist_cm": 81.5, "chest_cm": 105.0, "sandow_harmony_score": 84.0},
                {"date_iso": "2026-12-15", "weight_kg": 80.2, "waist_cm": 81.0, "chest_cm": 106.2, "sandow_harmony_score": 86.5},
            ],
            "profile_context": {
                "goal": "gain_visual_muscle",
                "height_cm": 180.0,
                "weight_kg": 80.2,
                "wrist_cm": 17.5,
            },
        },
        require_auth=True,
        validator=_validate_analytics,
    )

    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="End-to-end smoke test for SandowOS ADK backend.")
    parser.add_argument(
        "--base-url",
        default=os.getenv("ADK_BASE_URL", "http://localhost:8080"),
        help="Target backend base URL (or set ADK_BASE_URL).",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("ADK_API_KEY") or os.getenv("APP_SHARED_SECRET"),
        help="Shared secret for HMAC-signed X-App-Signature authentication (or set ADK_API_KEY).",
    )
    parser.add_argument(
        "--id-token",
        default=os.getenv("GOOGLE_ID_TOKEN"),
        help="Optional Google OIDC ID token for Authorization Bearer authentication.",
    )
    parser.add_argument(
        "--user-email",
        default=os.getenv("SMOKE_USER_EMAIL", "smoke-test@sandowos.local"),
        help="Email header used for X-App-Signature canonical signing (hashed server-side).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=90.0,
        help="Per-request HTTP timeout in seconds (default: 90).",
    )
    parser.add_argument(
        "--no-photo",
        action="store_true",
        help="Omit base64 sample JPEG from /v1/intake/sandow-assess and /v1/nutrition/estimate.",
    )
    parser.add_argument(
        "--in-process-mock",
        action="store_true",
        help="Run smoke test offline against in-process FastAPI app with mocked ADK responses.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.in_process_mock:
        print("Running SandowOS backend smoke test in OFFLINE IN-PROCESS MOCK mode...")
        client, mock_key, app = _create_in_process_mock_client()
        try:
            with client:
                results = run_smoke_suite(
                    client,
                    api_key=mock_key,
                    id_token=None,
                    user_email=args.user_email,
                    include_photo=not args.no_photo,
                )
        finally:
            app.dependency_overrides.clear()
    else:
        base_url = args.base_url.rstrip("/")
        print(f"Running SandowOS backend smoke test against {base_url} ...")
        with httpx.Client(base_url=base_url, timeout=args.timeout) as client:
            results = run_smoke_suite(
                client,
                api_key=args.api_key,
                id_token=args.id_token,
                user_email=args.user_email,
                include_photo=not args.no_photo,
            )

    print("")
    print(f"{'STATUS':<8} {'CHECK':<20} {'CODE':<6} {'LATENCY':<9} {'DETAIL'}")
    print("-" * 96)
    failed = 0
    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        if not r.passed:
            failed += 1
        code_str = str(r.status_code) if r.status_code is not None else "ERR"
        print(f"{tag:<8} {r.name:<20} {code_str:<6} {f'{r.duration_ms}ms':<9} {r.summary}")

    print("-" * 96)
    passed = len(results) - failed
    print(f"Summary: {passed}/{len(results)} endpoints passed Pydantic schema & contract validation.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
