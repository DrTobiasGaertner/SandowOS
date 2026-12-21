"""Per-user Local JSON Repository matching the exact `UserSheetRepo` interface.

Used when `STORAGE_MODE=local` (for example on Workspace domains that restrict
external Google Drive OAuth sessions). Keeps Google SSO login active while
routing all 7 canonical tabs (`Profile`, `TrainingPlan`, `LiftLogs`,
`NutritionLogs`, `BodyMeasurements`, `AnalyticsSnapshots`, `Logs`) to a
per-user atomic JSON file at `/tmp/sandowos_data/<user_hash>.json` and
compressed photos to `/tmp/sandowos_data/photos/<user_hash>/`.
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.sheet_repo import (
    ANATOMICAL_MUSCLES,
    TAB_SCHEMAS,
    _DATA_URI_PREFIX_RE,
    _ISO_DATE_RE,
    _object_to_row,
    _parse_iso_dt,
    _resolve_anatomical_muscles,
    _row_to_object,
    _utc_now_iso,
)

DEFAULT_LOCAL_DATA_DIR = Path(os.getenv("LOCAL_DATA_DIR", "/tmp/sandowos_data"))
MAX_LOCAL_LOG_ROWS = 2000

_SAFE_HASH_RE = re.compile(r"[^A-Za-z0-9_-]")
_LOCKS_GUARD = threading.Lock()
_FILE_LOCKS: dict[str, threading.RLock] = {}


def _get_file_lock(file_path: Path) -> threading.RLock:
    key = str(file_path.resolve())
    with _LOCKS_GUARD:
        lock = _FILE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _FILE_LOCKS[key] = lock
        return lock


def _sanitize_user_hash(user_hash: str) -> str:
    cleaned = _SAFE_HASH_RE.sub("", str(user_hash or "").strip())[:64]
    if not cleaned:
        raise ValueError("A valid user_hash is required for LocalJsonRepo.")
    return cleaned


def _empty_store_payload(user_hash: str) -> dict[str, Any]:
    now = _utc_now_iso()
    return {
        "version": 1,
        "user_hash": user_hash,
        "created_at": now,
        "updated_at": now,
        "tabs": {tab: [] for tab in TAB_SCHEMAS},
    }


def _normalize_record(tab_name: str, row_obj: dict[str, Any]) -> dict[str, Any]:
    """Normalize a row dict through the exact same schema serialization as `UserSheetRepo`."""
    return _row_to_object(tab_name, _object_to_row(tab_name, row_obj))


class LocalJsonRepo:
    """Thread-safe local JSON repository implementing the full `UserSheetRepo` interface."""

    def __init__(
        self,
        user_hash: str,
        *,
        data_dir: str | Path | None = None,
    ) -> None:
        self.user_hash = _sanitize_user_hash(user_hash)
        base_dir = Path(data_dir) if data_dir is not None else Path(os.getenv("LOCAL_DATA_DIR", str(DEFAULT_LOCAL_DATA_DIR)))
        self.data_dir = base_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass
        self.file_path = self.data_dir / f"{self.user_hash}.json"
        self.photos_dir = self.data_dir / "photos" / self.user_hash
        self._lock = _get_file_lock(self.file_path)
        self.cache: dict[str, str] = {}

    def reset_clients(self, _credentials: Any = None) -> None:
        """No-op kept for interface parity with `UserSheetRepo`."""
        return None

    def _read_store_unlocked(self) -> tuple[dict[str, Any], bool]:
        if not self.file_path.is_file():
            data = _empty_store_payload(self.user_hash)
            self._write_store_unlocked(data)
            return data, True
        try:
            raw = self.file_path.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("tabs"), dict):
                raise ValueError("Invalid local store payload")
        except (OSError, ValueError):
            data = _empty_store_payload(self.user_hash)
            self._write_store_unlocked(data)
            return data, True

        tabs = parsed["tabs"]
        changed = False
        for tab in TAB_SCHEMAS:
            if not isinstance(tabs.get(tab), list):
                tabs[tab] = []
                changed = True
        if changed:
            self._write_store_unlocked(parsed)
        return parsed, False

    def _write_store_unlocked(self, payload: dict[str, Any]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload["updated_at"] = _utc_now_iso()
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.user_hash}.", suffix=".tmp", dir=str(self.data_dir))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(serialized)
            os.replace(tmp_name, self.file_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # ------------------------ Provisioning & Generic CRUD ------------------------

    def get_or_create_user_spreadsheet(self) -> dict[str, Any]:
        """Initialize or open `/tmp/sandowos_data/<user_hash>.json` for the signed-in user."""
        with self._lock:
            _store, created = self._read_store_unlocked()
        return {
            "spreadsheet_id": f"local:{self.user_hash}",
            "spreadsheet_url": "",
            "spreadsheet_name": "SandowOS_DB (Local)",
            "folder_url": "",
            "storage_mode": "local",
            "storage_path": str(self.file_path),
            "created": created,
        }

    def get_rows(self, tab_name: str, *, limit: int | None = None, reverse: bool = False) -> list[dict[str, Any]]:
        if tab_name not in TAB_SCHEMAS:
            raise ValueError(f"Unknown SandowOS tab: {tab_name}")
        with self._lock:
            store, _ = self._read_store_unlocked()
            rows = [dict(r) for r in store["tabs"][tab_name] if isinstance(r, dict)]
        if limit and limit > 0:
            rows = rows[-limit:]
        if reverse:
            rows.reverse()
        return rows

    def append_row(self, tab_name: str, row_obj: dict[str, Any]) -> dict[str, Any]:
        if tab_name not in TAB_SCHEMAS:
            raise ValueError(f"Unknown SandowOS tab: {tab_name}")
        record = _normalize_record(tab_name, row_obj)
        with self._lock:
            store, _ = self._read_store_unlocked()
            tab_rows = store["tabs"][tab_name]
            tab_rows.append(record)
            if tab_name == "Logs" and len(tab_rows) > MAX_LOCAL_LOG_ROWS:
                store["tabs"][tab_name] = tab_rows[-MAX_LOCAL_LOG_ROWS:]
            self._write_store_unlocked(store)
        return dict(record)

    # ------------------------ Domain Operations (All 7 Tabs) ------------------------

    def get_profile(self) -> dict[str, Any] | None:
        rows = self.get_rows("Profile", limit=1)
        return rows[0] if rows else None

    def upsert_profile(self, profile_patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            store, _ = self._read_store_unlocked()
            existing_rows = store["tabs"]["Profile"]
            existing = existing_rows[0] if existing_rows and isinstance(existing_rows[0], dict) else {}
            merged = {
                **existing,
                **(profile_patch or {}),
                "updated_at": (profile_patch or {}).get("updated_at") or _utc_now_iso(),
            }
            record = _normalize_record("Profile", merged)
            store["tabs"]["Profile"] = [record]
            self._write_store_unlocked(store)
        return dict(record)

    def get_training_plan(self) -> list[dict[str, Any]]:
        return self.get_rows("TrainingPlan")

    def replace_training_plan(self, plan_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = [_normalize_record("TrainingPlan", r) for r in (plan_rows or [])]
        with self._lock:
            store, _ = self._read_store_unlocked()
            store["tabs"]["TrainingPlan"] = normalized
            self._write_store_unlocked(store)
        return [dict(r) for r in normalized]

    def append_lift_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("LiftLogs", entry)

    def get_lift_logs(self, limit: int = 250) -> list[dict[str, Any]]:
        return self.get_rows("LiftLogs", limit=limit)

    def get_lifts_last_n_days(self, n: int = 14) -> list[dict[str, Any]]:
        days = max(1, int(n or 14))
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        all_rows = self.get_rows("LiftLogs")
        out: list[dict[str, Any]] = []
        for row in all_rows:
            dt = _parse_iso_dt(row.get("timestamp_iso"))
            if dt and dt >= cutoff:
                out.append(row)
        return out

    def get_rolling_muscle_volume(self, days: int = 10) -> dict[str, Any]:
        window_days = max(1, int(days or 10))
        recent_lifts = self.get_lifts_last_n_days(window_days)
        muscles: dict[str, dict[str, Any]] = {
            m: {
                "muscle": m,
                "effective_sets": 0.0,
                "direct_sets": 0,
                "secondary_sets": 0,
                "tonnage_kg": 0.0,
                "last_trained_iso": "",
            }
            for m in ANATOMICAL_MUSCLES
        }

        for row in recent_lifts:
            ts = str(row.get("timestamp_iso") or "")
            try:
                tonnage = float(row.get("reps") or 0) * float(row.get("weight_kg") or 0)
            except (TypeError, ValueError):
                tonnage = 0.0

            seen_primary: set[str] = set()
            for m in _resolve_anatomical_muscles(row.get("muscle_group_primary")):
                if m in muscles and m not in seen_primary:
                    seen_primary.add(m)
                    muscles[m]["effective_sets"] += 1.0
                    muscles[m]["direct_sets"] += 1
                    muscles[m]["tonnage_kg"] += tonnage
                    if ts and ts > muscles[m]["last_trained_iso"]:
                        muscles[m]["last_trained_iso"] = ts

            sec_csv = str(row.get("muscle_groups_secondary_csv") or "")
            if sec_csv:
                seen_sec: set[str] = set()
                for token in sec_csv.split(","):
                    for m in _resolve_anatomical_muscles(token):
                        if m in muscles and m not in seen_primary and m not in seen_sec:
                            seen_sec.add(m)
                            muscles[m]["effective_sets"] += 0.5
                            muscles[m]["secondary_sets"] += 1
                            if ts and ts > muscles[m]["last_trained_iso"]:
                                muscles[m]["last_trained_iso"] = ts

        for m in muscles:
            muscles[m]["effective_sets"] = round(muscles[m]["effective_sets"], 1)
            muscles[m]["tonnage_kg"] = round(muscles[m]["tonnage_kg"], 1)

        return {
            "window_days": window_days,
            "computed_at": _utc_now_iso(),
            "total_sets": len(recent_lifts),
            "muscles": muscles,
        }

    def append_nutrition_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        return self.append_row("NutritionLogs", entry)

    def get_nutrition_logs(self, limit: int = 200) -> list[dict[str, Any]]:
        return self.get_rows("NutritionLogs", limit=limit)

    def get_nutrition_range(self, start: str | None, end: str | None) -> list[dict[str, Any]]:
        start_dt = _parse_iso_dt(start) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        end_dt = _parse_iso_dt(end)
        if end_dt is None:
            end_dt = datetime.now(timezone.utc) + timedelta(days=1)
        elif isinstance(end, str) and _ISO_DATE_RE.match(end.strip()):
            end_dt = end_dt + timedelta(days=1) - timedelta(milliseconds=1)

        all_rows = self.get_rows("NutritionLogs")
        out: list[dict[str, Any]] = []
        for row in all_rows:
            ts_dt = _parse_iso_dt(row.get("timestamp_iso"))
            if ts_dt and start_dt <= ts_dt <= end_dt:
                out.append(row)
        return out

    def update_nutrition_log(self, entry_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        target = str(entry_id or "").strip()
        if not target:
            raise ValueError("entry_id is required.")
        with self._lock:
            store, _ = self._read_store_unlocked()
            rows = store["tabs"]["NutritionLogs"]
            for idx, row in enumerate(rows):
                if str(row.get("entry_id") or "").strip() == target:
                    merged = {**row, **(patch or {}), "entry_id": target}
                    updated = _normalize_record("NutritionLogs", merged)
                    rows[idx] = updated
                    self._write_store_unlocked(store)
                    return dict(updated)
        raise KeyError(f"Nutrition log entry not found: {target}")

    def delete_nutrition_log(self, entry_id: str) -> dict[str, Any]:
        target = str(entry_id or "").strip()
        if not target:
            raise ValueError("entry_id is required.")
        with self._lock:
            store, _ = self._read_store_unlocked()
            rows = store["tabs"]["NutritionLogs"]
            for idx, row in enumerate(rows):
                if str(row.get("entry_id") or "").strip() == target:
                    deleted = rows.pop(idx)
                    self._write_store_unlocked(store)
                    return {"deleted": True, "entry_id": target, "deleted_entry": dict(deleted)}
        raise KeyError(f"Nutrition log entry not found: {target}")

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

    def save_photo_to_drive(
        self,
        base64_data: str,
        mime_type: str = "image/jpeg",
        filename: str | None = None,
        category: str = "intake",
    ) -> str:
        """Persist compressed photo locally under `/tmp/sandowos_data/photos/<user_hash>/` and return an opaque ID."""
        safe_mime = mime_type if mime_type in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"
        ext = "png" if "png" in safe_mime else ("webp" if "webp" in safe_mime else "jpg")
        prefix = "meal" if category == "meal" else "intake"
        photo_id = f"{prefix}-{uuid.uuid4().hex[:12]}"

        clean_b64 = _DATA_URI_PREFIX_RE.sub("", str(base64_data or "").strip())
        decoded = base64.b64decode(clean_b64)

        self.photos_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.photos_dir, 0o700)
        except OSError:
            pass

        photo_path = self.photos_dir / f"{photo_id}.{ext}"
        fd, tmp_name = tempfile.mkstemp(prefix=f".{photo_id}.", suffix=".tmp", dir=str(self.photos_dir))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(decoded)
            os.replace(tmp_name, photo_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

        return f"local-photo:{photo_id}"

    def save_sandow_assessment(
        self,
        user: dict[str, Any],
        measurements: dict[str, Any],
        photo_drive_file_id: str,
        sandow_report: dict[str, Any],
    ) -> dict[str, Any]:
        m = measurements or {}
        now_iso = _utc_now_iso()
        today_iso = now_iso[:10]
        report_json = sandow_report if isinstance(sandow_report, str) else json.dumps(sandow_report or {})

        profile_patch: dict[str, Any] = {
            "user_id": user["user_id"],
            "email": user["email"],
            "updated_at": now_iso,
            "sandow_report_json": report_json,
        }
        for field in (
            "height_cm",
            "weight_kg",
            "neck_cm",
            "chest_cm",
            "waist_cm",
            "hips_cm",
            "bicep_left_cm",
            "bicep_right_cm",
            "forearm_cm",
            "thigh_cm",
            "calf_cm",
            "wrist_cm",
        ):
            if m.get(field) not in (None, ""):
                profile_patch[field] = m[field]

        updated_profile = self.upsert_profile(profile_patch)

        if m.get("bicep_left_cm") not in (None, "") and m.get("bicep_right_cm") not in (None, ""):
            avg_bicep: Any = round((float(m["bicep_left_cm"]) + float(m["bicep_right_cm"])) / 2.0, 2)
        else:
            avg_bicep = m.get("bicep_cm") or m.get("bicep_left_cm") or m.get("bicep_right_cm") or ""

        measurement_entry = self.append_body_measurement(
            {
                "entry_id": str(uuid.uuid4()),
                "date_iso": today_iso,
                "weight_kg": m.get("weight_kg") or updated_profile.get("weight_kg") or "",
                "neck_cm": m.get("neck_cm") or "",
                "chest_cm": m.get("chest_cm") or "",
                "waist_cm": m.get("waist_cm") or "",
                "hips_cm": m.get("hips_cm") or "",
                "bicep_cm": avg_bicep,
                "forearm_cm": m.get("forearm_cm") or "",
                "thigh_cm": m.get("thigh_cm") or "",
                "calf_cm": m.get("calf_cm") or "",
                "photo_drive_file_id": photo_drive_file_id or "",
                "sandow_score_json": report_json,
            }
        )
        return {"profile": updated_profile, "measurement_entry": measurement_entry}
