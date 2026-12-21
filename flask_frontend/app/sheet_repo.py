"""Per-user Google Drive & Google Sheets Repository (Python port of `SheetRepo.gs`).

Uses `google-api-python-client` authenticated with each signed-in user's OAuth 2.0
credentials (`drive.file` + `spreadsheets` scopes) so all fitness data and photos
live exclusively inside each user's own Google Drive:
  - Folder: `"SandowOS Fitness Data"`
  - Spreadsheet: `"SandowOS_DB"` (all 7 canonical tabs with styled frozen headers)
  - Subfolder: `"SandowOS_Photos"` (intake & meal photos; ONLY Drive file IDs saved in Sheets)
"""

from __future__ import annotations

import base64
import io
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload

DATA_FOLDER_NAME = "SandowOS Fitness Data"
SPREADSHEET_TITLE = "SandowOS_DB"
PHOTOS_SUBFOLDER_NAME = "SandowOS_Photos"

# Exact 7-tab canonical schema mirrored from `/adk_backend/app/tools/sheet_schemas.py` and `SheetRepo.gs`
TAB_SCHEMAS: dict[str, list[str]] = {
    "Profile": [
        "user_id",
        "email",
        "updated_at",
        "last_intake_date",
        "next_intake_due",
        "goal",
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
        "hours_per_week",
        "equipment",
        "isolation_machines_json",
        "compound_lifts_json",
        "sandow_report_json",
    ],
    "TrainingPlan": [
        "plan_id",
        "quarter_label",
        "created_at",
        "day_name",
        "exercise_name",
        "category",
        "target_muscles_csv",
        "sets",
        "reps_range",
        "rest_seconds",
        "notes",
    ],
    "LiftLogs": [
        "log_id",
        "timestamp_iso",
        "session_id",
        "exercise_name",
        "muscle_group_primary",
        "muscle_groups_secondary_csv",
        "set_number",
        "reps",
        "weight_kg",
        "rpe",
        "rest_seconds_taken",
        "notes",
    ],
    "NutritionLogs": [
        "entry_id",
        "timestamp_iso",
        "meal_type",
        "input_mode",
        "description",
        "calories",
        "protein_g",
        "carbs_g",
        "fat_g",
        "fiber_g",
        "confidence",
        "raw_ai_json",
    ],
    "BodyMeasurements": [
        "entry_id",
        "date_iso",
        "weight_kg",
        "neck_cm",
        "chest_cm",
        "waist_cm",
        "hips_cm",
        "bicep_cm",
        "forearm_cm",
        "thigh_cm",
        "calf_cm",
        "photo_drive_file_id",
        "sandow_score_json",
    ],
    "AnalyticsSnapshots": [
        "snapshot_id",
        "generated_at",
        "horizon",
        "summary_md",
        "recommendations_json",
        "metrics_json",
    ],
    "Logs": [
        "timestamp_iso",
        "level",
        "component",
        "user_hash",
        "action",
        "correlation_id",
        "duration_ms",
        "status",
        "message",
        "metadata_json",
    ],
}

ANATOMICAL_MUSCLES: list[str] = [
    "chest",
    "front_delts",
    "side_delts",
    "rear_delts",
    "traps",
    "upper_back_lats",
    "lower_back",
    "biceps",
    "triceps",
    "forearms",
    "abs_core",
    "obliques",
    "glutes",
    "quads",
    "hamstrings",
    "calves",
]

MUSCLE_ALIAS_MAP: dict[str, list[str]] = {
    "chest": ["chest"],
    "pectorals": ["chest"],
    "pecs": ["chest"],
    "front_delts": ["front_delts"],
    "anterior_delts": ["front_delts"],
    "side_delts": ["side_delts"],
    "lateral_delts": ["side_delts"],
    "rear_delts": ["rear_delts"],
    "posterior_delts": ["rear_delts"],
    "shoulders": ["front_delts", "side_delts"],
    "delts": ["front_delts", "side_delts"],
    "traps": ["traps"],
    "neck": ["traps"],
    "upper_back_lats": ["upper_back_lats"],
    "upper_back": ["upper_back_lats"],
    "lats": ["upper_back_lats"],
    "back": ["upper_back_lats"],
    "lower_back": ["lower_back"],
    "erectors": ["lower_back"],
    "biceps": ["biceps"],
    "triceps": ["triceps"],
    "forearms": ["forearms"],
    "abs_core": ["abs_core"],
    "abs": ["abs_core"],
    "core": ["abs_core"],
    "obliques": ["obliques"],
    "glutes": ["glutes"],
    "quads": ["quads"],
    "quadriceps": ["quads"],
    "hamstrings": ["hamstrings"],
    "hams": ["hamstrings"],
    "calves": ["calves"],
}

_DATA_URI_PREFIX_RE = re.compile(r"^data:image/[a-zA-Z0-9.+-]+;base64,", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _col_letter(col_count: int) -> str:
    """Convert 1-based column count (e.g. 23 -> 'W') to A1 column letters."""
    result = ""
    n = col_count
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_iso_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    s = str(value).strip()
    if not s:
        return None
    try:
        if _ISO_DATE_RE.match(s):
            return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _object_to_row(tab_name: str, obj: dict[str, Any]) -> list[Any]:
    headers = TAB_SCHEMAS[tab_name]
    row: list[Any] = []
    for col in headers:
        val = obj.get(col, "") if obj else ""
        if val is None:
            row.append("")
        elif col.endswith("_json") and not isinstance(val, str):
            row.append(json.dumps(val, ensure_ascii=False, separators=(",", ":")))
        elif col.endswith("_csv") and isinstance(val, (list, tuple)):
            row.append(",".join(str(v).strip() for v in val if str(v).strip()))
        else:
            row.append(val)
    return row


def _row_to_object(tab_name: str, values: list[Any]) -> dict[str, Any]:
    headers = TAB_SCHEMAS[tab_name]
    padded = list(values) + [""] * max(0, len(headers) - len(values))
    return dict(zip(headers, padded[: len(headers)]))


def _resolve_anatomical_muscles(raw_name: Any) -> list[str]:
    clean = re.sub(r"[\s/-]+", "_", str(raw_name or "").strip().lower())
    if not clean:
        return []
    if clean in MUSCLE_ALIAS_MAP:
        return MUSCLE_ALIAS_MAP[clean]
    return [clean] if clean in ANATOMICAL_MUSCLES else []


class UserSheetRepo:
    """Per-request Google Drive + Google Sheets repository bound to one user's OAuth credentials."""

    def __init__(
        self,
        credentials: Credentials | None = None,
        *,
        cache: dict[str, str] | None = None,
        drive_service: Any | None = None,
        sheets_service: Any | None = None,
        on_token_refreshed: Callable[[Credentials], None] | None = None,
    ) -> None:
        self.credentials = credentials
        self.cache: dict[str, str] = cache if cache is not None else {}
        self._drive = drive_service
        self._sheets = sheets_service
        self._on_token_refreshed = on_token_refreshed
        self._schema_verified = False

    def _ensure_fresh_credentials(self) -> Credentials:
        """Guarantee valid user OAuth credentials before Drive/Sheets API calls (never ADC)."""
        if self.credentials is None:
            raise PermissionError("Missing user Google OAuth credentials for Drive/Sheets.")
        if self.credentials.expired:
            if not self.credentials.refresh_token:
                raise PermissionError(
                    "Google OAuth access token expired and no refresh_token is available. Please sign in again."
                )
            self.credentials.refresh(GoogleAuthRequest())
            if callable(self._on_token_refreshed):
                self._on_token_refreshed(self.credentials)
            # Rebuild discovery clients so they use the newly refreshed access token
            self._drive = None
            self._sheets = None
        return self.credentials

    def reset_clients(self, credentials: Credentials) -> None:
        """Replace credentials (e.g. after forced refresh) and clear cached API clients."""
        self.credentials = credentials
        self._drive = None
        self._sheets = None

    @property
    def drive(self) -> Any:
        if self._drive is None:
            creds = self._ensure_fresh_credentials()
            self._drive = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._drive

    @property
    def sheets(self) -> Any:
        if self._sheets is None:
            creds = self._ensure_fresh_credentials()
            self._sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)
        return self._sheets

    def _file_is_active(self, file_id: str) -> dict[str, Any] | None:
        try:
            meta = (
                self.drive.files()
                .get(fileId=file_id, fields="id,name,trashed,webViewLink")
                .execute()
            )
            if meta and not meta.get("trashed"):
                return meta
        except HttpError as exc:
            # Propagate 401 auth errors instead of silently masking invalid OAuth tokens
            if getattr(getattr(exc, "resp", None), "status", None) == 401:
                raise
            return None
        return None

    def get_or_create_data_folder(self) -> dict[str, str]:
        cached_id = self.cache.get("data_folder_id")
        if cached_id:
            meta = self._file_is_active(cached_id)
            if meta:
                url = meta.get("webViewLink") or f"https://drive.google.com/drive/folders/{cached_id}"
                self.cache["folder_url"] = url
                return {"id": cached_id, "url": url}

        query = (
            f"name = '{DATA_FOLDER_NAME}' and "
            "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        res = self.drive.files().list(q=query, spaces="drive", fields="files(id,name,webViewLink)", pageSize=5).execute()
        files = res.get("files") or []
        if files:
            folder_id = files[0]["id"]
            folder_url = files[0].get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}"
            self.cache["data_folder_id"] = folder_id
            self.cache["folder_url"] = folder_url
            return {"id": folder_id, "url": folder_url}

        created = (
            self.drive.files()
            .create(
                body={
                    "name": DATA_FOLDER_NAME,
                    "mimeType": "application/vnd.google-apps.folder",
                },
                fields="id,webViewLink",
            )
            .execute()
        )
        folder_id = created["id"]
        folder_url = created.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}"
        self.cache["data_folder_id"] = folder_id
        self.cache["folder_url"] = folder_url
        return {"id": folder_id, "url": folder_url}

    def get_or_create_photos_folder(self) -> str:
        cached_id = self.cache.get("photos_folder_id")
        if cached_id and self._file_is_active(cached_id):
            return cached_id

        data_folder = self.get_or_create_data_folder()
        query = (
            f"name = '{PHOTOS_SUBFOLDER_NAME}' and "
            f"'{data_folder['id']}' in parents and "
            "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        res = self.drive.files().list(q=query, spaces="drive", fields="files(id,name)", pageSize=5).execute()
        files = res.get("files") or []
        if files:
            self.cache["photos_folder_id"] = files[0]["id"]
            return files[0]["id"]

        created = (
            self.drive.files()
            .create(
                body={
                    "name": PHOTOS_SUBFOLDER_NAME,
                    "mimeType": "application/vnd.google-apps.folder",
                    "parents": [data_folder["id"]],
                },
                fields="id",
            )
            .execute()
        )
        self.cache["photos_folder_id"] = created["id"]
        return created["id"]

    def ensure_schema(self, spreadsheet_id: str) -> None:
        if self._schema_verified:
            return

        meta = (
            self.sheets.spreadsheets()
            .get(spreadsheetId=spreadsheet_id, fields="sheets(properties(sheetId,title))")
            .execute()
        )
        existing_sheets: dict[str, int] = {
            s["properties"]["title"]: s["properties"]["sheetId"]
            for s in meta.get("sheets") or []
        }

        add_requests: list[dict[str, Any]] = []
        for tab_name in TAB_SCHEMAS:
            if tab_name not in existing_sheets:
                add_requests.append({"addSheet": {"properties": {"title": tab_name}}})

        if add_requests:
            resp = (
                self.sheets.spreadsheets()
                .batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": add_requests})
                .execute()
            )
            for reply in resp.get("replies") or []:
                added = reply.get("addSheet", {}).get("properties")
                if added:
                    existing_sheets[added["title"]] = added["sheetId"]

        # Read row 1 of all 7 tabs in a single batchGet
        header_ranges = [f"'{tab}'!A1:{_col_letter(len(cols))}1" for tab, cols in TAB_SCHEMAS.items()]
        batch_res = (
            self.sheets.spreadsheets()
            .values()
            .batchGet(spreadsheetId=spreadsheet_id, ranges=header_ranges)
            .execute()
        )
        value_ranges = batch_res.get("valueRanges") or []

        header_updates: list[dict[str, Any]] = []
        style_requests: list[dict[str, Any]] = []

        for idx, (tab_name, expected_headers) in enumerate(TAB_SCHEMAS.items()):
            current_row = (value_ranges[idx].get("values") or [[]])[0] if idx < len(value_ranges) else []
            if current_row != expected_headers:
                header_updates.append(
                    {
                        "range": f"'{tab_name}'!A1:{_col_letter(len(expected_headers))}1",
                        "values": [expected_headers],
                    }
                )
                sheet_id = existing_sheets[tab_name]
                style_requests.extend(
                    [
                        {
                            "updateSheetProperties": {
                                "properties": {
                                    "sheetId": sheet_id,
                                    "gridProperties": {"frozenRowCount": 1},
                                },
                                "fields": "gridProperties.frozenRowCount",
                            }
                        },
                        {
                            "repeatCell": {
                                "range": {
                                    "sheetId": sheet_id,
                                    "startRowIndex": 0,
                                    "endRowIndex": 1,
                                    "startColumnIndex": 0,
                                    "endColumnIndex": len(expected_headers),
                                },
                                "cell": {
                                    "userEnteredFormat": {
                                        "backgroundColor": {"red": 0.094, "green": 0.094, "blue": 0.106},
                                        "textFormat": {
                                            "foregroundColor": {"red": 0.961, "green": 0.769, "blue": 0.318},
                                            "bold": True,
                                            "fontSize": 10,
                                        },
                                    }
                                },
                                "fields": "userEnteredFormat(backgroundColor,textFormat)",
                            }
                        },
                    ]
                )

        if header_updates:
            self.sheets.spreadsheets().values().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"valueInputOption": "RAW", "data": header_updates},
            ).execute()

        # Delete default empty Sheet1 if present alongside canonical tabs
        if "Sheet1" in existing_sheets and len(existing_sheets) > 1:
            sheet1_vals = (
                self.sheets.spreadsheets()
                .values()
                .get(spreadsheetId=spreadsheet_id, range="'Sheet1'!A1:B2")
                .execute()
                .get("values")
            )
            if not sheet1_vals:
                style_requests.append({"deleteSheet": {"sheetId": existing_sheets["Sheet1"]}})

        if style_requests:
            self.sheets.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"requests": style_requests},
            ).execute()

        self._schema_verified = True

    def get_or_create_user_spreadsheet(self) -> dict[str, Any]:
        """Provision or open `"SandowOS Fitness Data/SandowOS_DB"` inside the user's Google Drive."""
        cached_id = self.cache.get("spreadsheet_id")
        if cached_id:
            meta = self._file_is_active(cached_id)
            if meta:
                self.ensure_schema(cached_id)
                data_folder = self.get_or_create_data_folder()
                url = meta.get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{cached_id}/edit"
                self.cache["spreadsheet_url"] = url
                return {
                    "spreadsheet_id": cached_id,
                    "spreadsheet_url": url,
                    "spreadsheet_name": meta.get("name") or SPREADSHEET_TITLE,
                    "folder_url": data_folder["url"],
                    "created": False,
                }

        data_folder = self.get_or_create_data_folder()
        self.get_or_create_photos_folder()

        query = (
            f"name = '{SPREADSHEET_TITLE}' and "
            f"'{data_folder['id']}' in parents and "
            "mimeType = 'application/vnd.google-apps.spreadsheet' and trashed = false"
        )
        res = (
            self.drive.files()
            .list(q=query, spaces="drive", fields="files(id,name,webViewLink)", pageSize=5)
            .execute()
        )
        files = res.get("files") or []
        if files:
            ss_id = files[0]["id"]
            ss_url = files[0].get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{ss_id}/edit"
            self.ensure_schema(ss_id)
            self.cache["spreadsheet_id"] = ss_id
            self.cache["spreadsheet_url"] = ss_url
            return {
                "spreadsheet_id": ss_id,
                "spreadsheet_url": ss_url,
                "spreadsheet_name": files[0].get("name") or SPREADSHEET_TITLE,
                "folder_url": data_folder["url"],
                "created": False,
            }

        created = (
            self.drive.files()
            .create(
                body={
                    "name": SPREADSHEET_TITLE,
                    "mimeType": "application/vnd.google-apps.spreadsheet",
                    "parents": [data_folder["id"]],
                },
                fields="id,name,webViewLink",
            )
            .execute()
        )
        ss_id = created["id"]
        ss_url = created.get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{ss_id}/edit"
        self.ensure_schema(ss_id)
        self.cache["spreadsheet_id"] = ss_id
        self.cache["spreadsheet_url"] = ss_url
        return {
            "spreadsheet_id": ss_id,
            "spreadsheet_url": ss_url,
            "spreadsheet_name": created.get("name") or SPREADSHEET_TITLE,
            "folder_url": data_folder["url"],
            "created": True,
        }

    def _spreadsheet_id(self) -> str:
        return self.get_or_create_user_spreadsheet()["spreadsheet_id"]

    def _get_sheet_id(self, tab_name: str) -> int:
        ss_id = self._spreadsheet_id()
        meta = (
            self.sheets.spreadsheets()
            .get(spreadsheetId=ss_id, fields="sheets(properties(sheetId,title))")
            .execute()
        )
        for s in meta.get("sheets") or []:
            if s["properties"]["title"] == tab_name:
                return int(s["properties"]["sheetId"])
        raise ValueError(f"Tab '{tab_name}' not found in spreadsheet.")

    # ------------------------ Generic CRUD Helpers ------------------------

    def get_rows(self, tab_name: str, *, limit: int | None = None, reverse: bool = False) -> list[dict[str, Any]]:
        if tab_name not in TAB_SCHEMAS:
            raise ValueError(f"Unknown SandowOS tab: {tab_name}")
        ss_id = self._spreadsheet_id()
        last_col = _col_letter(len(TAB_SCHEMAS[tab_name]))
        resp = (
            self.sheets.spreadsheets()
            .values()
            .get(spreadsheetId=ss_id, range=f"'{tab_name}'!A2:{last_col}")
            .execute()
        )
        raw_rows = resp.get("values") or []
        records = [_row_to_object(tab_name, r) for r in raw_rows if any(str(cell).strip() != "" for cell in r)]
        if limit and limit > 0:
            records = records[-limit:]
        if reverse:
            records.reverse()
        return records

    def append_row(self, tab_name: str, row_obj: dict[str, Any]) -> dict[str, Any]:
        if tab_name not in TAB_SCHEMAS:
            raise ValueError(f"Unknown SandowOS tab: {tab_name}")
        ss_id = self._spreadsheet_id()
        last_col = _col_letter(len(TAB_SCHEMAS[tab_name]))
        row_values = _object_to_row(tab_name, row_obj)
        self.sheets.spreadsheets().values().append(
            spreadsheetId=ss_id,
            range=f"'{tab_name}'!A1:{last_col}1",
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": [row_values]},
        ).execute()
        return _row_to_object(tab_name, row_values)

    # ------------------------ Domain Operations ------------------------

    def get_profile(self) -> dict[str, Any] | None:
        rows = self.get_rows("Profile", limit=1)
        return rows[0] if rows else None

    def upsert_profile(self, profile_patch: dict[str, Any]) -> dict[str, Any]:
        ss_id = self._spreadsheet_id()
        existing = self.get_profile() or {}
        merged = {
            **existing,
            **(profile_patch or {}),
            "updated_at": (profile_patch or {}).get("updated_at") or _utc_now_iso(),
        }
        row_values = _object_to_row("Profile", merged)
        last_col = _col_letter(len(TAB_SCHEMAS["Profile"]))
        self.sheets.spreadsheets().values().update(
            spreadsheetId=ss_id,
            range=f"'Profile'!A2:{last_col}2",
            valueInputOption="RAW",
            body={"values": [row_values]},
        ).execute()
        return _row_to_object("Profile", row_values)

    def get_training_plan(self) -> list[dict[str, Any]]:
        return self.get_rows("TrainingPlan")

    def replace_training_plan(self, plan_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ss_id = self._spreadsheet_id()
        last_col = _col_letter(len(TAB_SCHEMAS["TrainingPlan"]))
        self.sheets.spreadsheets().values().clear(
            spreadsheetId=ss_id,
            range=f"'TrainingPlan'!A2:{last_col}",
            body={},
        ).execute()
        if not plan_rows:
            return []
        matrix = [_object_to_row("TrainingPlan", r) for r in plan_rows]
        self.sheets.spreadsheets().values().update(
            spreadsheetId=ss_id,
            range=f"'TrainingPlan'!A2:{last_col}{len(matrix) + 1}",
            valueInputOption="RAW",
            body={"values": matrix},
        ).execute()
        return [_row_to_object("TrainingPlan", r) for r in matrix]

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

    def _find_nutrition_row_index(self, entry_id: str) -> tuple[int, dict[str, Any]]:
        target = str(entry_id or "").strip()
        if not target:
            raise ValueError("entry_id is required.")
        ss_id = self._spreadsheet_id()
        last_col = _col_letter(len(TAB_SCHEMAS["NutritionLogs"]))
        resp = (
            self.sheets.spreadsheets()
            .values()
            .get(spreadsheetId=ss_id, range=f"'NutritionLogs'!A2:{last_col}")
            .execute()
        )
        rows = resp.get("values") or []
        for idx, raw in enumerate(rows):
            if raw and str(raw[0]).strip() == target:
                return idx + 2, _row_to_object("NutritionLogs", raw)
        raise KeyError(f"Nutrition log entry not found: {target}")

    def update_nutrition_log(self, entry_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        row_idx, existing = self._find_nutrition_row_index(entry_id)
        merged = {**existing, **(patch or {}), "entry_id": str(entry_id).strip()}
        row_values = _object_to_row("NutritionLogs", merged)
        ss_id = self._spreadsheet_id()
        last_col = _col_letter(len(TAB_SCHEMAS["NutritionLogs"]))
        self.sheets.spreadsheets().values().update(
            spreadsheetId=ss_id,
            range=f"'NutritionLogs'!A{row_idx}:{last_col}{row_idx}",
            valueInputOption="RAW",
            body={"values": [row_values]},
        ).execute()
        return _row_to_object("NutritionLogs", row_values)

    def delete_nutrition_log(self, entry_id: str) -> dict[str, Any]:
        row_idx, existing = self._find_nutrition_row_index(entry_id)
        ss_id = self._spreadsheet_id()
        sheet_id = self._get_sheet_id("NutritionLogs")
        self.sheets.spreadsheets().batchUpdate(
            spreadsheetId=ss_id,
            body={
                "requests": [
                    {
                        "deleteDimension": {
                            "range": {
                                "sheetId": sheet_id,
                                "dimension": "ROWS",
                                "startIndex": row_idx - 1,  # 0-based inclusive
                                "endIndex": row_idx,        # 0-based exclusive
                            }
                        }
                    }
                ]
            },
        ).execute()
        return {"deleted": True, "entry_id": str(entry_id).strip(), "deleted_entry": existing}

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
        """Upload compressed photo privately into user's `"SandowOS_Photos"` Drive subfolder."""
        photos_folder_id = self.get_or_create_photos_folder()
        safe_mime = mime_type if mime_type in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"
        ext = "png" if "png" in safe_mime else ("webp" if "webp" in safe_mime else "jpg")
        prefix = "meal" if category == "meal" else "intake"
        ts_slug = _utc_now_iso().replace(":", "-").replace(".", "-")
        final_name = filename or f"sandow-{prefix}-{ts_slug}.{ext}"

        clean_b64 = _DATA_URI_PREFIX_RE.sub("", str(base64_data or "").strip())
        decoded = base64.b64decode(clean_b64)
        media = MediaIoBaseUpload(io.BytesIO(decoded), mimetype=safe_mime, resumable=False)
        created = (
            self.drive.files()
            .create(
                body={"name": final_name, "parents": [photos_folder_id]},
                media_body=media,
                fields="id",
            )
            .execute()
        )
        return str(created["id"])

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
