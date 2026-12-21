"""Comprehensive unit & integration tests for SandowOS Flask Frontend.

Compatible with both `python3 -m unittest` and `pytest`.
"""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

FRONTEND_DIR = Path(__file__).resolve().parent.parent
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from app.adk_client import AdkClient, compute_app_signature
from app.auth import (
    GOOGLE_TOKEN_URI,
    OAUTH_SCOPES,
    SESSION_ID_KEY,
    SESSION_USER_KEY,
    get_user_google_credentials,
    store_oauth_session,
)
from app.logger import hash_user_email, redact_string, sanitize_value
from app.main import create_app
from app.sheet_repo import TAB_SCHEMAS, UserSheetRepo

SAMPLE_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9").decode("ascii")


class InMemorySheetRepo:
    """Deterministic in-memory stand-in matching UserSheetRepo interface."""

    def __init__(self) -> None:
        self.tabs: dict[str, list[dict[str, Any]]] = {name: [] for name in TAB_SCHEMAS}
        self.photos: list[dict[str, Any]] = []
        self.created = True
        self.cache: dict[str, str] = {}

    def get_or_create_user_spreadsheet(self) -> dict[str, Any]:
        was_created = self.created
        self.created = False
        return {
            "spreadsheet_id": "mock-ss-1",
            "spreadsheet_url": "https://docs.google.com/spreadsheets/d/mock-ss-1/edit",
            "spreadsheet_name": "SandowOS_DB",
            "folder_url": "https://drive.google.com/drive/folders/mock-folder-1",
            "created": was_created,
        }

    def get_rows(self, tab_name: str, *, limit: int | None = None, reverse: bool = False) -> list[dict[str, Any]]:
        rows = list(self.tabs[tab_name])
        if limit and limit > 0:
            rows = rows[-limit:]
        if reverse:
            rows.reverse()
        return rows

    def append_row(self, tab_name: str, row_obj: dict[str, Any]) -> dict[str, Any]:
        rec = {col: row_obj.get(col, "") for col in TAB_SCHEMAS[tab_name]}
        self.tabs[tab_name].append(rec)
        return rec

    def get_profile(self) -> dict[str, Any] | None:
        return self.tabs["Profile"][0] if self.tabs["Profile"] else None

    def upsert_profile(self, patch: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_profile() or {}
        merged = {**existing, **(patch or {})}
        rec = {col: merged.get(col, "") for col in TAB_SCHEMAS["Profile"]}
        self.tabs["Profile"] = [rec]
        return rec

    def get_training_plan(self) -> list[dict[str, Any]]:
        return self.get_rows("TrainingPlan")

    def replace_training_plan(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.tabs["TrainingPlan"] = [{col: r.get(col, "") for col in TAB_SCHEMAS["TrainingPlan"]} for r in rows]
        return self.get_training_plan()

    def append_lift_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("LiftLogs", entry)

    def get_lifts_last_n_days(self, n: int = 14) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=n)
        out = []
        for r in self.tabs["LiftLogs"]:
            ts = str(r.get("timestamp_iso") or "").replace("Z", "+00:00")
            try:
                if datetime.fromisoformat(ts) >= cutoff:
                    out.append(r)
            except ValueError:
                pass
        return out

    def get_rolling_muscle_volume(self, days: int = 10) -> dict[str, Any]:
        # Delegate to real calculation logic using UserSheetRepo method bound onto self
        return UserSheetRepo.get_rolling_muscle_volume(self, days=days)  # type: ignore[arg-type]

    def append_nutrition_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("NutritionLogs", entry)

    def get_nutrition_range(self, start: str | None, end: str | None) -> list[dict[str, Any]]:
        return UserSheetRepo.get_nutrition_range(self, start, end)  # type: ignore[arg-type]

    def update_nutrition_log(self, entry_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        for idx, row in enumerate(self.tabs["NutritionLogs"]):
            if row["entry_id"] == entry_id:
                merged = {**row, **patch, "entry_id": entry_id}
                self.tabs["NutritionLogs"][idx] = {col: merged.get(col, "") for col in TAB_SCHEMAS["NutritionLogs"]}
                return self.tabs["NutritionLogs"][idx]
        raise KeyError(entry_id)

    def delete_nutrition_log(self, entry_id: str) -> dict[str, Any]:
        for idx, row in enumerate(self.tabs["NutritionLogs"]):
            if row["entry_id"] == entry_id:
                deleted = self.tabs["NutritionLogs"].pop(idx)
                return {"deleted": True, "entry_id": entry_id, "deleted_entry": deleted}
        raise KeyError(entry_id)

    def append_body_measurement(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("BodyMeasurements", entry)

    def get_body_measurements(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.get_rows("BodyMeasurements", limit=limit)

    def append_analytics_snapshot(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("AnalyticsSnapshots", entry)

    def get_analytics_snapshots(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.get_rows("AnalyticsSnapshots", limit=limit)

    def append_log_row(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("Logs", entry)

    def save_photo_to_drive(self, base64_data: str, mime_type: str = "image/jpeg", filename: str | None = None, category: str = "intake") -> str:
        fid = f"drive-photo-{len(self.photos) + 1}"
        self.photos.append({"id": fid, "mime_type": mime_type, "category": category, "len": len(base64_data)})
        return fid

    def save_sandow_assessment(self, user: dict[str, Any], measurements: dict[str, Any], photo_drive_file_id: str, sandow_report: dict[str, Any]) -> dict[str, Any]:
        return UserSheetRepo.save_sandow_assessment(self, user, measurements, photo_drive_file_id, sandow_report)  # type: ignore[arg-type]


class MockAdkClient:
    """Captures outbound requests to ADK backend and returns realistic responses."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def check_health(self, correlation_id: str | None = None) -> dict[str, Any]:
        return {"ok": True, "latency_ms": 14, "models": {"fast_multimodal": "gemini-3.5-flash"}}

    def intake_chat(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        self.calls.append({"route": "/v1/intake/chat", "payload": payload, "cid": correlation_id})
        return {
            "correlation_id": correlation_id,
            "session_id": payload.get("session_id") or "intake-1",
            "assistant_reply": "Plan ready!",
            "collected_state": payload.get("collected_state") or {"goal": "gain_visual_muscle"},
            "missing_fields": [],
            "is_complete": True,
            "plan_id": "plan-1",
            "quarter_label": "2026-Q4",
            "sandow_report": {"harmony_score": 86.0},
            "training_plan": [
                {
                    "day_name": "Day 1 — Upper",
                    "exercise_name": "Barbell Bench Press",
                    "category": "compound",
                    "target_muscles_csv": "chest,front_delts,triceps",
                    "sets": 4,
                    "reps_range": "6-8",
                    "rest_seconds": 150,
                    "notes": "Focus on chest.",
                }
            ],
        }

    def assess_sandow(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        self.calls.append({"route": "/v1/intake/sandow-assess", "payload": payload, "cid": correlation_id})
        return {
            "correlation_id": correlation_id,
            "harmony_score": 85.5,
            "anchor": {"method": "wrist", "wrist_cm": 17.5},
            "v_taper_ratio": 1.31,
            "bicep_symmetry": {"diff_cm": 0.2},
            "comparison_table": [{"body_part": "chest", "actual_cm": 106, "ideal_cm": 113.7, "pct_of_ideal": 93.2, "status": "on_target"}],
            "lagging_areas": ["calves"],
            "recommended_focus_muscles": ["calves"],
            "mannequin_status": {"calves": "priority"},
            "visual_assessment_md": "Solid symmetry.",
            "symmetry_observations": ["Balanced upper frame."],
            "posture_cues": ["Neutral ribcage."],
            "confidence": 0.84,
            "disclaimer": "Fitness coaching only.",
        }

    def estimate_nutrition(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        self.calls.append({"route": "/v1/nutrition/estimate", "payload": payload, "cid": correlation_id})
        return {
            "correlation_id": correlation_id,
            "meal_type": payload["meal_type"],
            "input_mode": "photo" if payload.get("image_base64") else "text",
            "description": "Grilled chicken breast & basmati rice",
            "detected_items": [
                {"name": "Grilled chicken breast", "portion": "200g", "calories": 330.0, "protein_g": 62.0, "carbs_g": 0.0, "fat_g": 7.2, "fiber_g": 0.0}
            ],
            "total_calories": 525.0,
            "protein_g": 66.0,
            "carbs_g": 42.0,
            "fat_g": 7.6,
            "fiber_g": 1.2,
            "confidence": 0.88,
            "assumptions": ["Skinless chicken breast."],
        }

    def assess_analytics(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        self.calls.append({"route": "/v1/analytics/assess", "payload": payload, "cid": correlation_id})
        return {
            "correlation_id": correlation_id,
            "snapshot_id": "snap-101",
            "generated_at": "2026-12-21T11:30:00Z",
            "current_goal": payload["current_goal"],
            "short_term": {"horizon_label": "short_term", "window_description": "2-4w", "status": "on_track", "summary_md": "Good 14d momentum.", "highlights": ["4 sessions/wk"]},
            "mid_term": {"horizon_label": "mid_term", "window_description": "1-3m", "status": "needs_adjustment", "summary_md": "Calves need volume.", "highlights": ["Bench e1RM +4kg"]},
            "long_term": {"horizon_label": "long_term", "window_description": "3-12m", "status": "on_track", "summary_md": "On pace for Sandow target.", "highlights": ["Harmony +3%"]},
            "key_trends": ["Upper strength rising"],
            "plateau_warnings": [],
            "next_week_adjustments": ["Add 2 sets calves"],
            "action_items": [
                {"priority": "high", "category": "training", "title": "Add calf work", "action": "4x15 2x/wk", "rationale": "Lagging part"}
            ],
            "metrics": {"current_goal": payload["current_goal"]},
        }


class FlaskFrontendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.repo = InMemorySheetRepo()
        self.adk = MockAdkClient()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "unit-test-secret-key-32-bytes-long",
                "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
                "GOOGLE_CLIENT_SECRET": "test-client-secret",
                "SESSION_COOKIE_SECURE": False,
                "SESSION_STORE_DIR": self._tmp_dir.name,
                "SHEET_REPO_FACTORY": lambda: self.repo,
                "ADK_CLIENT_FACTORY": lambda: self.adk,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self._tmp_dir.cleanup()

    def _authenticate(self, email: str = "athlete@example.com") -> None:
        from app.auth import _write_server_token_bundle

        sid = "test-session-id-0123456789abcdef"
        with self.app.app_context():
            _write_server_token_bundle(
                sid,
                {
                    "access_token": "ya29.mock-access-token-valid",
                    "refresh_token": "1//mock-refresh-token",
                    "expires_at": time.time() + 3600,
                    "expiry_iso": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                    "scopes": list(OAUTH_SCOPES),
                    "drive_cache": {},
                },
            )
        with self.client.session_transaction() as sess:
            sess[SESSION_ID_KEY] = sid
            sess[SESSION_USER_KEY] = {
                "user_id": "google-sub-123",
                "email": email,
                "user_hash": hash_user_email(email),
                "display_name": "Eugen Sandow",
                "avatar_url": "",
                "initials": "ES",
            }

    def test_unauthenticated_redirects_and_api_401(self) -> None:
        r_health = self.client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.get_json()["status"], "ok")

        r_home = self.client.get("/")
        self.assertEqual(r_home.status_code, 302)
        self.assertIn("/login", r_home.headers["Location"])

        r_login = self.client.get("/login")
        self.assertEqual(r_login.status_code, 200)
        self.assertIn(b"Sign in with Google", r_login.data)

        r_api = self.client.get("/api/bootstrap")
        self.assertEqual(r_api.status_code, 401)
        self.assertEqual(r_api.get_json()["code"], "unauthorized")

    def test_authenticated_index_and_static_js_contain_no_secrets_or_apps_script(self) -> None:
        self._authenticate()
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.data.decode("utf-8")
        self.assertIn("page-intake", html)
        self.assertIn("page-lifts", html)
        self.assertIn("page-nutrition", html)
        self.assertIn("page-analytics", html)
        self.assertIn("/static/app.js", html)
        self.assertNotIn("test-client-secret", html)
        self.assertNotIn("google.script.run", html)

        js_resp = self.client.get("/static/app.js")
        self.assertEqual(js_resp.status_code, 200)
        js_txt = js_resp.data.decode("utf-8")
        js_resp.close()
        self.assertNotIn("google.script.run", js_txt)
        self.assertIn("/api/bootstrap", js_txt)
        self.assertIn("/api/nutrition/estimate", js_txt)
        self.assertIn("/api/analytics/assess", js_txt)

    def test_full_end_to_end_api_workflow(self) -> None:
        self._authenticate()

        # 1. Bootstrap
        b = self.client.get("/api/bootstrap")
        self.assertEqual(b.status_code, 200)
        bdata = b.get_json()
        self.assertTrue(bdata["first_login_sheet_created"])
        self.assertEqual(bdata["user"]["email"], "athlete@example.com")
        self.assertIn("next_intake_due", bdata)
        self.assertTrue(bdata["connection_status"]["adk_ok"])

        # 2. Intake Chat
        c = self.client.post("/api/intake/chat", json={"message": "Build my plan"})
        self.assertEqual(c.status_code, 200)
        cdata = c.get_json()
        self.assertTrue(cdata["is_complete"])
        self.assertEqual(len(cdata["training_plan"]), 1)

        # 3. Sandow Assess with photo -> Drive photo stored, ONLY file ID in BodyMeasurements
        s = self.client.post(
            "/api/intake/sandow-assess",
            json={
                "image_base64": "data:image/jpeg;base64," + SAMPLE_JPEG_B64,
                "mime_type": "image/jpeg",
                "measurements": {"wrist_cm": 17.5, "chest_cm": 106.0, "waist_cm": 81.0},
            },
        )
        self.assertEqual(s.status_code, 200)
        sdata = s.get_json()
        self.assertEqual(sdata["photo_drive_file_id"], "drive-photo-1")
        self.assertEqual(len(self.repo.photos), 1)
        self.assertEqual(self.repo.tabs["BodyMeasurements"][0]["photo_drive_file_id"], "drive-photo-1")

        # 4. Save Quarterly Plan (+90d next_intake_due)
        p = self.client.post(
            "/api/plan/save",
            json={
                "collected_state": {"goal": "gain_visual_muscle", "weight_kg": 80, "wrist_cm": 17.5},
                "training_plan": cdata["training_plan"],
                "sandow_report": sdata["sandow_report"],
            },
        )
        self.assertEqual(p.status_code, 200)
        pdata = p.get_json()
        self.assertEqual(len(self.repo.tabs["TrainingPlan"]), 1)
        self.assertTrue(pdata["profile"]["next_intake_due"])

        # 5. Log Lift + Muscle Heatmap
        l = self.client.post(
            "/api/lifts/log",
            json={
                "exercise_name": "Barbell Bench Press",
                "muscle_group_primary": "chest",
                "muscle_groups_secondary_csv": "front_delts,triceps",
                "set_number": 1,
                "reps": 8,
                "weight_kg": 85.0,
                "rpe": 8.5,
            },
        )
        self.assertEqual(l.status_code, 200)
        ldata = l.get_json()
        self.assertEqual(ldata["rolling_10d_muscles"]["muscles"]["chest"]["effective_sets"], 1.0)
        self.assertEqual(ldata["rolling_10d_muscles"]["muscles"]["triceps"]["effective_sets"], 0.5)

        hm = self.client.get("/api/lifts/muscle-heatmap?days=10")
        self.assertEqual(hm.status_code, 200)
        self.assertEqual(hm.get_json()["muscles"]["chest"]["effective_sets"], 1.0)

        # 6. Nutrition: Estimate -> Save -> Query -> Update -> Delete
        ne = self.client.post(
            "/api/nutrition/estimate",
            json={"meal_type": "lunch", "text_description": "200g chicken, 150g rice", "image_base64": SAMPLE_JPEG_B64},
        )
        self.assertEqual(ne.status_code, 200)
        self.assertEqual(len(self.repo.tabs["NutritionLogs"]), 0, "Estimate must not save yet")
        self.assertEqual(len(self.repo.photos), 1, "Estimate must not save orphaned photo")

        ns = self.client.post(
            "/api/nutrition/log",
            json={
                "meal_type": "lunch",
                "input_mode": "photo",
                "description": "Chicken & rice (tweaked)",
                "calories": 580,
                "protein_g": 64,
                "carbs_g": 45,
                "fat_g": 12,
                "fiber_g": 2,
                "confidence": 0.88,
                "image_base64": SAMPLE_JPEG_B64,
                "user_edited": True,
            },
        )
        self.assertEqual(ns.status_code, 200)
        entry = ns.get_json()["entry"]
        self.assertEqual(len(self.repo.photos), 2)
        self.assertNotIn(SAMPLE_JPEG_B64, entry["raw_ai_json"])
        self.assertEqual(json.loads(entry["raw_ai_json"])["photo_drive_file_id"], "drive-photo-2")

        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        nl = self.client.get(f"/api/nutrition/logs?date={today_iso}")
        self.assertEqual(nl.status_code, 200)
        self.assertEqual(nl.get_json()["totals"]["calories"], 580.0)

        nu = self.client.put(
            f"/api/nutrition/{entry['entry_id']}",
            json={"meal_type": "dinner", "description": "Updated bowl", "calories": 610, "protein_g": 65, "carbs_g": 50, "fat_g": 14, "fiber_g": 3},
        )
        self.assertEqual(nu.status_code, 200)
        self.assertEqual(nu.get_json()["entry"]["calories"], 610.0)
        self.assertEqual(json.loads(nu.get_json()["entry"]["raw_ai_json"])["photo_drive_file_id"], "drive-photo-2")

        nd = self.client.delete(f"/api/nutrition/{entry['entry_id']}")
        self.assertEqual(nd.status_code, 200)
        self.assertTrue(nd.get_json()["deleted"])
        self.assertEqual(len(self.repo.tabs["NutritionLogs"]), 0)

        # 7. Analytics Dataset + Assess (no raw email PII forwarded + 3-horizon persisted)
        ad = self.client.get("/api/analytics/data?range=90d")
        self.assertEqual(ad.status_code, 200)
        self.assertEqual(ad.get_json()["range_key"], "90d")

        aa = self.client.post("/api/analytics/assess", json={"range_key": "90d"})
        self.assertEqual(aa.status_code, 200)
        adk_analytics_payload = self.adk.calls[-1]["payload"]
        self.assertNotIn("email", adk_analytics_payload["profile_context"])
        saved_snap = self.repo.tabs["AnalyticsSnapshots"][0]
        persisted = json.loads(saved_snap["metrics_json"])
        self.assertEqual(persisted["assessment"]["short_term"]["status"], "on_track")
        self.assertEqual(persisted["assessment"]["long_term"]["status"], "on_track")

        # 8. Logout clears session
        lo = self.client.post("/logout", headers={"Accept": "application/json"})
        self.assertEqual(lo.status_code, 200)
        self.assertEqual(self.client.get("/api/bootstrap").status_code, 401)

    def test_adk_client_hmac_signature_and_headers(self) -> None:
        captured: dict[str, Any] = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured["headers"] = dict(req.headers)
            captured["url"] = str(req.url)
            return httpx.Response(200, json={"ok": True})

        transport = httpx.MockTransport(handler)
        with httpx.Client(transport=transport) as hc:
            client = AdkClient(
                base_url="https://sandow-os-adk-gwp7owlkoq-uc.a.run.app",
                api_key="shared-test-key",
                http_client=hc,
            )
            res = client.intake_chat(
                {"message": "hi"},
                user_email="user@example.com",
                user_id="sub-1",
                correlation_id="cid-xyz",
            )
            self.assertTrue(res["ok"])
            ts = captured["headers"]["x-app-timestamp"]
            expected_sig = compute_app_signature(
                secret="shared-test-key",
                timestamp=ts,
                method="POST",
                path="/v1/intake/chat",
                user_email="user@example.com",
            )
            self.assertEqual(captured["headers"]["x-app-signature"], expected_sig)
            self.assertEqual(captured["headers"]["x-correlation-id"], "cid-xyz")

    def test_logger_redacts_secrets_images_and_emails(self) -> None:
        raw = f"Email alice@example.com Bearer supersecrettoken12345 data:image/jpeg;base64,{SAMPLE_JPEG_B64}"
        cleaned = redact_string(raw)
        self.assertNotIn("alice@example.com", cleaned)
        self.assertNotIn("supersecrettoken12345", cleaned)
        self.assertNotIn(SAMPLE_JPEG_B64, cleaned)
        self.assertIn("[EMAIL_HASH:", cleaned)

        sanitized = sanitize_value({"api_key": "secret123", "image_base64": SAMPLE_JPEG_B64, "photo_drive_file_id": "abc123"})
        self.assertEqual(sanitized["api_key"], "[REDACTED_TOKEN]")
        self.assertEqual(sanitized["image_base64"], "[REDACTED_IMAGE]")
        self.assertEqual(sanitized["photo_drive_file_id"], "abc123")

    def test_user_sheet_repo_provisions_drive_and_7_tabs(self) -> None:
        created_files: list[dict[str, Any]] = []
        batch_updates: list[dict[str, Any]] = []
        value_batch_updates: list[dict[str, Any]] = []

        class _Exec:
            def __init__(self, payload: Any) -> None:
                self._payload = payload

            def execute(self) -> Any:
                return self._payload

        class _FakeDriveFiles:
            def list(self, **kwargs: Any) -> _Exec:
                return _Exec({"files": []})

            def get(self, fileId: str, **kwargs: Any) -> _Exec:
                return _Exec({"id": fileId, "name": "SandowOS_DB", "trashed": False, "webViewLink": f"https://drive/{fileId}"})

            def create(self, body: dict[str, Any], media_body: Any = None, **kwargs: Any) -> _Exec:
                fid = f"file-{len(created_files) + 1}"
                created_files.append({"id": fid, "body": body, "has_media": media_body is not None})
                return _Exec({"id": fid, "name": body.get("name"), "webViewLink": f"https://drive/{fid}"})

        class _FakeDrive:
            def files(self) -> _FakeDriveFiles:
                return _FakeDriveFiles()

        class _FakeValues:
            def batchGet(self, **kwargs: Any) -> _Exec:
                return _Exec({"valueRanges": [{"values": []} for _ in TAB_SCHEMAS]})

            def batchUpdate(self, spreadsheetId: str, body: dict[str, Any]) -> _Exec:
                value_batch_updates.append(body)
                return _Exec({})

            def get(self, **kwargs: Any) -> _Exec:
                return _Exec({"values": []})

        class _FakeSpreadsheets:
            def get(self, **kwargs: Any) -> _Exec:
                return _Exec({"sheets": [{"properties": {"sheetId": 0, "title": "Sheet1"}}]})

            def batchUpdate(self, spreadsheetId: str, body: dict[str, Any]) -> _Exec:
                batch_updates.append(body)
                replies = []
                for idx, req in enumerate(body.get("requests") or [], start=1):
                    if "addSheet" in req:
                        replies.append({"addSheet": {"properties": {"sheetId": idx, "title": req["addSheet"]["properties"]["title"]}}})
                return _Exec({"replies": replies})

            def values(self) -> _FakeValues:
                return _FakeValues()

        class _FakeSheets:
            def spreadsheets(self) -> _FakeSpreadsheets:
                return _FakeSpreadsheets()

        repo = UserSheetRepo(drive_service=_FakeDrive(), sheets_service=_FakeSheets())
        info = repo.get_or_create_user_spreadsheet()
        self.assertTrue(info["created"])
        names = [f["body"]["name"] for f in created_files]
        self.assertEqual(names, ["SandowOS Fitness Data", "SandowOS_Photos", "SandowOS_DB"])
        added_tabs = [
            req["addSheet"]["properties"]["title"]
            for req in batch_updates[0]["requests"]
            if "addSheet" in req
        ]
        self.assertEqual(added_tabs, list(TAB_SCHEMAS.keys()))
        self.assertEqual(len(value_batch_updates[0]["data"]), 7)

        photo_id = repo.save_photo_to_drive(SAMPLE_JPEG_B64, mime_type="image/jpeg", category="meal")
        self.assertTrue(photo_id.startswith("file-"))
        self.assertTrue(created_files[-1]["has_media"])
        self.assertEqual(created_files[-1]["body"]["parents"], ["file-2"])

    def test_oauth_redirect_forces_select_account_and_https_via_proxy_fix(self) -> None:
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlparse

        from app.auth import oauth

        # Stub OIDC metadata discovery so the test runs offline without network calls
        fake_metadata = {
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_endpoint": "https://oauth2.googleapis.com/token",
        }
        with patch.object(oauth.google, "load_server_metadata", return_value=fake_metadata):
            resp = self.client.get(
                "/login/google",
                headers={
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-Host": "sandow-os-web-example.a.run.app",
                },
            )
        self.assertEqual(resp.status_code, 302)
        parsed = urlparse(resp.headers["Location"])
        qs = parse_qs(parsed.query)
        self.assertEqual(parsed.netloc, "accounts.google.com")
        self.assertEqual(qs.get("prompt"), ["select_account consent"])
        self.assertEqual(qs.get("access_type"), ["offline"])
        self.assertEqual(
            qs.get("redirect_uri"),
            ["https://sandow-os-web-example.a.run.app/auth/callback"],
        )

    def test_logout_clears_session_cookie_and_redirects_to_login(self) -> None:
        self._authenticate()
        resp = self.client.post("/logout")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))
        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        # Subsequent API call is rejected with 401
        self.assertEqual(self.client.get("/api/bootstrap").status_code, 401)

    def test_favicon_returns_204_and_unknown_routes_return_404(self) -> None:
        fav = self.client.get("/favicon.ico")
        self.assertEqual(fav.status_code, 204)
        self.assertEqual(fav.data, b"")

        not_found = self.client.get("/does-not-exist")
        self.assertEqual(not_found.status_code, 404)

    def test_oauth_redirect_uri_env_used_verbatim_in_login_and_callback(self) -> None:
        import os
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlparse

        from app.auth import oauth

        custom_uri = "https://sandow-os-web-custom.a.run.app/auth/callback"
        fake_metadata = {
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_endpoint": "https://oauth2.googleapis.com/token",
        }
        with patch.dict(os.environ, {"OAUTH_REDIRECT_URI": custom_uri}):
            with patch.object(oauth.google, "load_server_metadata", return_value=fake_metadata):
                r_login = self.client.get("/login/google")
                self.assertEqual(r_login.status_code, 302)
                qs = parse_qs(urlparse(r_login.headers["Location"]).query)
                self.assertEqual(qs.get("redirect_uri"), [custom_uri])
                state_val = qs["state"][0]

            captured: dict[str, Any] = {}

            def fake_authorize_access_token() -> dict[str, Any]:
                from flask import session as active_session

                captured["state_entry"] = active_session.get(f"_state_google_{state_val}")
                return {
                    "access_token": "ya29.test",
                    "userinfo": {"sub": "s1", "email": "u@example.com", "name": "Test User"},
                }

            with patch.object(oauth.google, "authorize_access_token", side_effect=fake_authorize_access_token):
                r_cb = self.client.get(f"/auth/callback?code=abc&state={state_val}")
                self.assertEqual(r_cb.status_code, 302)
                self.assertEqual(captured["state_entry"]["data"]["redirect_uri"], custom_uri)

    def test_auth_callback_logs_full_exception_and_traceback(self) -> None:
        import io
        from contextlib import redirect_stderr
        from unittest.mock import patch

        from app.auth import oauth

        stderr_buf = io.StringIO()
        with patch.object(oauth.google, "authorize_access_token", side_effect=RuntimeError("boom_oauth_detail")):
            with self.assertLogs(level="ERROR") as cm:
                with redirect_stderr(stderr_buf):
                    resp = self.client.get("/auth/callback?code=bad&state=missing")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login?error=", resp.headers["Location"])
        joined_logs = "\n".join(cm.output)
        self.assertIn("RuntimeError", joined_logs)
        self.assertIn("boom_oauth_detail", joined_logs)
        self.assertIn("Traceback", stderr_buf.getvalue())
        self.assertIn("boom_oauth_detail", stderr_buf.getvalue())

    def test_server_side_token_store_keeps_cookie_small_and_refreshes_expired_token(self) -> None:
        from unittest.mock import patch

        from google.oauth2.credentials import Credentials

        # Verify large OAuth tokens (access_token + refresh_token + id_token) stay server-side
        big_access = "ya29." + ("A" * 1800)
        big_refresh = "1//" + ("B" * 900)
        big_id_token = "eyJhbGciOiJSUzI1NiJ9." + ("C" * 1500) + ".sig"

        with self.app.test_request_context("/auth/callback"):
            # Reject accidentally passing an id_token JWT as access_token
            with self.assertRaises(ValueError):
                store_oauth_session(
                    {"access_token": big_id_token, "expires_in": 3600},
                    {"sub": "s1", "email": "user@example.com"},
                )

            # Store valid access_token, refresh_token, expires_at (already expired to test auto-refresh)
            store_oauth_session(
                {
                    "access_token": big_access,
                    "refresh_token": big_refresh,
                    "id_token": big_id_token,
                    "expires_at": time.time() - 120,
                    "scope": " ".join(OAUTH_SCOPES),
                },
                {"sub": "s1", "email": "user@example.com", "name": "Test Athlete"},
            )

            from flask import session as active_session

            self.assertIn(SESSION_ID_KEY, active_session)
            self.assertIn(SESSION_USER_KEY, active_session)
            cookie_json = json.dumps(dict(active_session))
            self.assertLess(len(cookie_json), 600, "Cookie payload must remain tiny well under 4KB")
            self.assertNotIn(big_access, cookie_json)
            self.assertNotIn(big_refresh, cookie_json)
            self.assertNotIn(big_id_token, cookie_json)

            # Confirm Credentials construction & automatic refresh when expired
            def fake_refresh(creds_self: Credentials, _req: Any) -> None:
                creds_self.token = "ya29.refreshed-fresh-token"
                creds_self.expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)

            with patch.object(Credentials, "refresh", fake_refresh):
                creds = get_user_google_credentials()
            self.assertIsNotNone(creds)
            assert creds is not None
            self.assertEqual(creds.token, "ya29.refreshed-fresh-token")
            self.assertEqual(creds.refresh_token, big_refresh)
            self.assertEqual(creds.token_uri, GOOGLE_TOKEN_URI)
            self.assertEqual(creds.client_id, "test-client-id.apps.googleusercontent.com")
            self.assertEqual(creds.client_secret, "test-client-secret")
            self.assertEqual(list(creds.scopes), OAUTH_SCOPES)

            # Subsequent call reads the persisted refreshed token without needing refresh again
            creds2 = get_user_google_credentials()
            self.assertIsNotNone(creds2)
            assert creds2 is not None
            self.assertEqual(creds2.token, "ya29.refreshed-fresh-token")

    def test_drive_401_http_error_clears_session_and_returns_401(self) -> None:
        from unittest.mock import MagicMock, patch

        from googleapiclient.errors import HttpError

        self._authenticate()
        fake_resp = MagicMock()
        fake_resp.status = 401
        fake_resp.reason = "Unauthorized"
        http_401 = HttpError(fake_resp, b'{"error":{"code":401,"message":"Active session is invalid. Error code: 4"}}')

        with patch.object(self.repo, "get_or_create_user_spreadsheet", side_effect=http_401):
            with patch("app.main.get_user_google_credentials", return_value=None):
                resp = self.client.get("/api/bootstrap")
        self.assertEqual(resp.status_code, 401)
        data = resp.get_json()
        self.assertEqual(data["code"], "unauthorized")
        self.assertIn("/login", data["login_url"])

    def test_expired_token_without_refresh_token_redirects_to_login_instead_of_500(self) -> None:
        from app.auth import OAuthReauthRequired, _write_server_token_bundle

        sid = "expired-no-refresh-sid-0123456789"
        with self.app.app_context():
            _write_server_token_bundle(
                sid,
                {
                    "access_token": "ya29.expired-no-refresh",
                    "refresh_token": None,
                    "expires_at": time.time() - 300,
                    "scopes": list(OAUTH_SCOPES),
                    "drive_cache": {},
                },
            )

        with self.client.session_transaction() as sess:
            sess[SESSION_ID_KEY] = sid
            sess[SESSION_USER_KEY] = {
                "user_id": "sub-exp",
                "email": "expired@example.com",
                "user_hash": hash_user_email("expired@example.com"),
                "display_name": "Expired User",
                "avatar_url": "",
                "initials": "EU",
            }

        # Helper raises OAuthReauthRequired when raise_on_auth_error=True
        with self.app.test_request_context("/"):
            from flask import session as req_sess

            req_sess[SESSION_ID_KEY] = sid
            req_sess[SESSION_USER_KEY] = {"email": "expired@example.com"}
            with self.assertRaises(OAuthReauthRequired):
                get_user_google_credentials(raise_on_auth_error=True)

        # Restore expired server bundle and verify page route redirects cleanly to /login (no 500 RefreshError)
        with self.app.app_context():
            _write_server_token_bundle(
                sid,
                {
                    "access_token": "ya29.expired-no-refresh",
                    "refresh_token": None,
                    "expires_at": time.time() - 300,
                    "scopes": list(OAUTH_SCOPES),
                    "drive_cache": {},
                },
            )
        r_page = self.client.get("/")
        self.assertEqual(r_page.status_code, 302)
        self.assertIn("/login", r_page.headers["Location"])

        # And API route returns clean 401 with login_url (no 500 RefreshError)
        with self.app.app_context():
            _write_server_token_bundle(
                sid,
                {
                    "access_token": "ya29.expired-no-refresh",
                    "refresh_token": None,
                    "expires_at": time.time() - 300,
                    "scopes": list(OAUTH_SCOPES),
                    "drive_cache": {},
                },
            )
        with self.client.session_transaction() as sess:
            sess[SESSION_ID_KEY] = sid
            sess[SESSION_USER_KEY] = {
                "user_id": "sub-exp",
                "email": "expired@example.com",
                "user_hash": hash_user_email("expired@example.com"),
                "display_name": "Expired User",
                "avatar_url": "",
                "initials": "EU",
            }
        r_api = self.client.get("/api/bootstrap")
        self.assertEqual(r_api.status_code, 401)
        self.assertEqual(r_api.get_json()["code"], "unauthorized")
        self.assertIn("/login", r_api.get_json()["login_url"])

    def test_dockerfile_uses_single_worker_multi_thread_gunicorn(self) -> None:
        dockerfile_text = (FRONTEND_DIR / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("--workers 1 --threads 8 --timeout 120", dockerfile_text)
        self.assertNotIn("--workers 2", dockerfile_text)

    def test_logger_preserves_boolean_token_flags_while_redacting_token_strings(self) -> None:
        sanitized = sanitize_value(
            {
                "has_access_token": True,
                "has_refresh_token": False,
                "access_token": "ya29.super-secret-token",
                "refresh_token": "1//super-secret-refresh",
            }
        )
        self.assertIs(sanitized["has_access_token"], True)
        self.assertIs(sanitized["has_refresh_token"], False)
        self.assertEqual(sanitized["access_token"], "[REDACTED_TOKEN]")
        self.assertEqual(sanitized["refresh_token"], "[REDACTED_TOKEN]")

    def test_auth_callback_logs_token_booleans_without_leaking_tokens(self) -> None:
        from unittest.mock import patch

        from app.auth import oauth

        secret_access = "ya29.NEVER_LOG_THIS_ACCESS_TOKEN_12345"
        secret_refresh = "1//NEVER_LOG_THIS_REFRESH_TOKEN_67890"
        fake_token = {
            "access_token": secret_access,
            "refresh_token": secret_refresh,
            "expires_in": 3600,
            "userinfo": {"sub": "sub-log-test", "email": "logtest@example.com", "name": "Log Tester"},
        }
        with patch.object(oauth.google, "authorize_access_token", return_value=fake_token):
            with self.assertLogs("sandowos.flask", level="INFO") as cm:
                resp = self.client.get("/auth/callback?code=ok&state=xyz")
        self.assertEqual(resp.status_code, 302)
        joined = "\n".join(cm.output)
        self.assertIn("has_access_token=True", joined)
        self.assertIn("has_refresh_token=True", joined)
        self.assertNotIn(secret_access, joined)
        self.assertNotIn(secret_refresh, joined)

        # Also inspect structured JSON formatting on LogRecords to verify metadata booleans survive sanitization
        from app.logger import CloudLoggingJsonFormatter

        formatter = CloudLoggingJsonFormatter()
        parsed_records = [json.loads(formatter.format(rec)) for rec in cm.records]
        cb_records = [r for r in parsed_records if r.get("action") == "auth.callback_tokens"]
        self.assertEqual(len(cb_records), 1)
        self.assertIs(cb_records[0]["metadata"]["has_access_token"], True)
        self.assertIs(cb_records[0]["metadata"]["has_refresh_token"], True)

    def test_api_bootstrap_logs_exact_401_reasons(self) -> None:
        from unittest.mock import MagicMock, patch

        from googleapiclient.errors import HttpError

        # 1) Missing session cookie
        with self.assertLogs("sandowos.flask", level="WARNING") as cm1:
            r1 = self.client.get("/api/bootstrap")
        self.assertEqual(r1.status_code, 401)
        self.assertEqual(r1.get_json()["reason"], "missing_session_user_no_cookie")
        self.assertIn("missing_session_user_no_cookie", "\n".join(cm1.output))

        # 2) Valid cookie with sid missing from server token store
        with self.client.session_transaction() as sess:
            sess[SESSION_ID_KEY] = "nonexistent-sid-0123456789abcdef"
            sess[SESSION_USER_KEY] = {
                "user_id": "sub-missing",
                "email": "missing@example.com",
                "user_hash": hash_user_email("missing@example.com"),
                "display_name": "Missing Token",
                "avatar_url": "",
                "initials": "MT",
            }
        with self.assertLogs("sandowos.flask", level="WARNING") as cm2:
            r2 = self.client.get("/api/bootstrap")
        self.assertEqual(r2.status_code, 401)
        self.assertEqual(r2.get_json()["reason"], "token_not_found_in_store")
        self.assertIn("token_not_found_in_store", "\n".join(cm2.output))

        # 3) Authenticated session, Drive API returns 401 and forced refresh fails
        self._authenticate()
        fake_resp = MagicMock()
        fake_resp.status = 401
        fake_resp.reason = "Unauthorized"
        http_401 = HttpError(fake_resp, b'{"error":{"code":401,"message":"Invalid Credentials"}}')
        with patch.object(self.repo, "get_or_create_user_spreadsheet", side_effect=http_401):
            with patch("app.main.get_user_google_credentials", return_value=None):
                with self.assertLogs("sandowos.flask", level="WARNING") as cm3:
                    r3 = self.client.get("/api/bootstrap")
        self.assertEqual(r3.status_code, 401)
        joined3 = "\n".join(cm3.output)
        self.assertIn("api_bootstrap returning 401", joined3)
        self.assertIn("Invalid Credentials", joined3)

    def test_local_storage_mode_routes_all_7_tabs_with_google_sso_and_no_drive_calls(self) -> None:
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlparse

        from app.auth import oauth
        from app.local_repo import LocalJsonRepo

        with tempfile.TemporaryDirectory() as local_data_dir, tempfile.TemporaryDirectory() as sess_dir:
            local_app = create_app(
                {
                    "TESTING": True,
                    "SECRET_KEY": "local-mode-secret-key-32-bytes-long",
                    "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
                    "GOOGLE_CLIENT_SECRET": "test-client-secret",
                    "SESSION_COOKIE_SECURE": False,
                    "SESSION_STORE_DIR": sess_dir,
                    "STORAGE_MODE": "local",
                    "LOCAL_DATA_DIR": local_data_dir,
                    "ADK_CLIENT_FACTORY": lambda: self.adk,
                }
            )
            client = local_app.test_client()

            # 1. Google SSO is still strictly required
            self.assertEqual(client.get("/api/bootstrap").status_code, 401)
            self.assertEqual(client.get("/").status_code, 302)

            # 2. /login/google uses openid email profile + select_account (no Drive scope needed)
            fake_metadata = {
                "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
                "token_endpoint": "https://oauth2.googleapis.com/token",
            }
            with patch.object(oauth.google, "load_server_metadata", return_value=fake_metadata):
                r_login = client.get("/login/google")
            self.assertEqual(r_login.status_code, 302)
            qs = parse_qs(urlparse(r_login.headers["Location"]).query)
            self.assertEqual(qs.get("prompt"), ["select_account"])
            self.assertEqual(qs.get("scope"), ["openid email profile"])

            # 3. Complete Google SSO callback (even without refresh_token)
            email = "workspace.user@gcp.altostrat.com"
            user_hash = hash_user_email(email)
            fake_token = {
                "access_token": "ya29.sso-only-access-token",
                "expires_in": 3600,
                "userinfo": {"sub": "sub-altostrat-1", "email": email, "name": "Workspace Athlete"},
            }
            with patch.object(oauth.google, "authorize_access_token", return_value=fake_token):
                r_cb = client.get("/auth/callback?code=ok&state=abc")
            self.assertEqual(r_cb.status_code, 302)

            # 4. Never touches Google Drive/Sheets API (UserSheetRepo is never constructed)
            with patch("app.main.UserSheetRepo", side_effect=AssertionError("Drive/Sheets must not be called in local mode")):
                # Bootstrap #1 creates /tmp/sandowos_data/<user_hash>.json
                b1 = client.get("/api/bootstrap")
                self.assertEqual(b1.status_code, 200)
                b1_data = b1.get_json()
                self.assertEqual(b1_data["storage_mode"], "local")
                self.assertTrue(b1_data["first_login_sheet_created"])
                self.assertEqual(b1_data["spreadsheet_url"], "")
                self.assertEqual(b1_data["connection_status"]["storage_mode"], "local")
                self.assertTrue(b1_data["connection_status"]["sheet_ok"])

                # Bootstrap #2 opens existing file
                b2 = client.get("/api/bootstrap")
                self.assertEqual(b2.status_code, 200)
                self.assertFalse(b2.get_json()["first_login_sheet_created"])

                # Sandow assessment -> Profile + BodyMeasurements + local photo file
                s = client.post(
                    "/api/intake/sandow-assess",
                    json={
                        "image_base64": "data:image/jpeg;base64," + SAMPLE_JPEG_B64,
                        "mime_type": "image/jpeg",
                        "measurements": {"wrist_cm": 17.5, "chest_cm": 106.0, "waist_cm": 81.0},
                    },
                )
                self.assertEqual(s.status_code, 200)
                sdata = s.get_json()
                self.assertTrue(sdata["photo_drive_file_id"].startswith("local-photo:"))

                # Save Plan -> Profile + TrainingPlan + BodyMeasurements + Logs
                p = client.post(
                    "/api/plan/save",
                    json={
                        "collected_state": {"goal": "gain_visual_muscle", "weight_kg": 80, "wrist_cm": 17.5},
                        "training_plan": [
                            {
                                "day_name": "Day 1 — Upper",
                                "exercise_name": "Barbell Bench Press",
                                "category": "compound",
                                "target_muscles_csv": "chest,front_delts,triceps",
                                "sets": 4,
                                "reps_range": "6-8",
                                "rest_seconds": 150,
                                "notes": "Strict pause.",
                            }
                        ],
                        "sandow_report": sdata["sandow_report"],
                    },
                )
                self.assertEqual(p.status_code, 200)

                # Log Lift -> LiftLogs + rolling 10d muscle volume + Logs
                l = client.post(
                    "/api/lifts/log",
                    json={
                        "exercise_name": "Barbell Bench Press",
                        "muscle_group_primary": "chest",
                        "muscle_groups_secondary_csv": "front_delts,triceps",
                        "set_number": 1,
                        "reps": 8,
                        "weight_kg": 90.0,
                        "rpe": 8.5,
                    },
                )
                self.assertEqual(l.status_code, 200)
                self.assertEqual(l.get_json()["rolling_10d_muscles"]["muscles"]["chest"]["effective_sets"], 1.0)

                # Nutrition CRUD -> NutritionLogs (create, read, update, delete)
                n1 = client.post(
                    "/api/nutrition/log",
                    json={
                        "meal_type": "lunch",
                        "input_mode": "photo",
                        "description": "Chicken & rice",
                        "calories": 550,
                        "protein_g": 60,
                        "carbs_g": 45,
                        "fat_g": 10,
                        "fiber_g": 3,
                        "image_base64": SAMPLE_JPEG_B64,
                    },
                )
                self.assertEqual(n1.status_code, 200)
                entry_id = n1.get_json()["entry"]["entry_id"]

                n2 = client.post(
                    "/api/nutrition/log",
                    json={
                        "meal_type": "dinner",
                        "input_mode": "text",
                        "description": "Salmon & potatoes",
                        "calories": 680,
                        "protein_g": 52,
                        "carbs_g": 55,
                        "fat_g": 24,
                        "fiber_g": 5,
                    },
                )
                self.assertEqual(n2.status_code, 200)
                entry2_id = n2.get_json()["entry"]["entry_id"]

                nu = client.put(
                    f"/api/nutrition/{entry_id}",
                    json={"meal_type": "lunch", "description": "Chicken & basmati", "calories": 600, "protein_g": 62, "carbs_g": 50, "fat_g": 11, "fiber_g": 4},
                )
                self.assertEqual(nu.status_code, 200)
                self.assertEqual(nu.get_json()["entry"]["calories"], 600.0)

                nd = client.delete(f"/api/nutrition/{entry2_id}")
                self.assertEqual(nd.status_code, 200)
                self.assertTrue(nd.get_json()["deleted"])

                # Analytics -> AnalyticsSnapshots + /api/analytics/data
                aa = client.post("/api/analytics/assess", json={"range_key": "90d"})
                self.assertEqual(aa.status_code, 200)
                ad = client.get("/api/analytics/data?range=30d")
                self.assertEqual(ad.status_code, 200)
                self.assertEqual(len(ad.get_json()["lift_logs"]), 1)
                self.assertEqual(len(ad.get_json()["nutrition_logs"]), 1)
                self.assertEqual(len(ad.get_json()["analytics_snapshots"]), 1)

            # 5. Verify on-disk JSON file at <local_data_dir>/<user_hash>.json has all 7 tabs populated & zero raw base64
            json_path = Path(local_data_dir) / f"{user_hash}.json"
            self.assertTrue(json_path.is_file())
            raw_text = json_path.read_text(encoding="utf-8")
            self.assertNotIn(SAMPLE_JPEG_B64, raw_text)
            stored = json.loads(raw_text)
            for tab in TAB_SCHEMAS:
                self.assertIn(tab, stored["tabs"])
                self.assertGreaterEqual(len(stored["tabs"][tab]), 1, f"Expected data persisted in local tab {tab}")

            # 6. Verify per-user isolation in LocalJsonRepo
            other_repo = LocalJsonRepo(user_hash=hash_user_email("other@example.com"), data_dir=local_data_dir)
            self.assertIsNone(other_repo.get_profile())
            self.assertEqual(other_repo.get_lift_logs(), [])

            # 7. Logout invalidates local-mode session
            self.assertEqual(client.post("/logout", headers={"Accept": "application/json"}).status_code, 200)
            self.assertEqual(client.get("/api/bootstrap").status_code, 401)

    def test_sheets_storage_mode_is_default_and_uses_user_sheet_repo(self) -> None:
        from unittest.mock import patch

        from app.auth import get_storage_mode
        from app.main import _get_repo

        with self.app.app_context():
            self.assertEqual(get_storage_mode(), "sheets")

        sheets_app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "sheets-mode-secret-key-32-bytes-long",
                "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
                "GOOGLE_CLIENT_SECRET": "test-client-secret",
                "SESSION_COOKIE_SECURE": False,
                "SESSION_STORE_DIR": self._tmp_dir.name,
                "STORAGE_MODE": "sheets",
            }
        )
        with sheets_app.test_request_context("/api/bootstrap"):
            self.assertEqual(get_storage_mode(), "sheets")
            with patch("app.main.get_user_google_credentials", return_value=object()):
                repo = _get_repo()
            self.assertIsInstance(repo, UserSheetRepo)


if __name__ == "__main__":
    unittest.main()
