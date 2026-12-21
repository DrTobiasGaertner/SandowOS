"""Canonical Google Sheet tab schemas for SandowOS.

This module is the single source of truth for all 7 tabs automatically
provisioned in each user's private Google Sheet, plus validation and
row-serialization helpers shared by FastAPI endpoints, ADK agents, and
Google Apps Script.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class TabName(StrEnum):
    PROFILE = "Profile"
    TRAINING_PLAN = "TrainingPlan"
    LIFT_LOGS = "LiftLogs"
    NUTRITION_LOGS = "NutritionLogs"
    BODY_MEASUREMENTS = "BodyMeasurements"
    ANALYTICS_SNAPSHOTS = "AnalyticsSnapshots"
    LOGS = "Logs"


class Goal(StrEnum):
    LOSE_WEIGHT = "lose_weight"
    GET_FIT = "get_fit"
    GET_ATHLETIC = "get_athletic"
    GAIN_VISUAL_MUSCLE = "gain_visual_muscle"


class Equipment(StrEnum):
    NONE = "none"
    HOME_GYM = "home_gym"
    FULL_GYM = "full_gym"


class ExerciseCategory(StrEnum):
    COMPOUND = "compound"
    ISOLATION = "isolation"


class NutritionInputMode(StrEnum):
    PHOTO = "photo"
    TEXT = "text"


class AnalyticsHorizon(StrEnum):
    SHORT_TERM = "short_term"
    MID_TERM = "mid_term"
    LONG_TERM = "long_term"


class LogComponent(StrEnum):
    APPS_SCRIPT = "apps_script"
    ADK_BACKEND = "adk_backend"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


CANONICAL_MUSCLE_GROUPS: tuple[str, ...] = (
    "neck",
    "chest",
    "shoulders",
    "traps",
    "lats",
    "upper_back",
    "lower_back",
    "biceps",
    "triceps",
    "forearms",
    "abs",
    "glutes",
    "quads",
    "hamstrings",
    "calves",
)


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    data_type: str  # string | float | int | iso_datetime | iso_date | enum | csv | json
    required: bool = False
    enum_values: tuple[str, ...] = field(default_factory=tuple)
    description: str = ""
    contains_pii: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "data_type": self.data_type,
            "required": self.required,
            "description": self.description,
        }
        if self.enum_values:
            payload["enum_values"] = list(self.enum_values)
        if self.contains_pii:
            payload["contains_pii"] = True
        return payload


@dataclass(frozen=True)
class SheetTabSchema:
    tab_name: TabName
    description: str
    columns: tuple[ColumnSpec, ...]

    @property
    def headers(self) -> list[str]:
        return [col.name for col in self.columns]

    def column_map(self) -> dict[str, ColumnSpec]:
        return {col.name: col for col in self.columns}

    def to_dict(self) -> dict[str, Any]:
        return {
            "tab_name": self.tab_name.value,
            "description": self.description,
            "headers": self.headers,
            "columns": [col.to_dict() for col in self.columns],
        }


SHEET_SCHEMAS: dict[TabName, SheetTabSchema] = {
    TabName.PROFILE: SheetTabSchema(
        tab_name=TabName.PROFILE,
        description="Single-row user fitness profile, baseline Sandow measurements, equipment, and quarterly report.",
        columns=(
            ColumnSpec("user_id", "string", required=True, description="Stable Google OIDC subject ID or user hash."),
            ColumnSpec("email", "string", required=True, contains_pii=True, description="User email stored only in their private Sheet."),
            ColumnSpec("updated_at", "iso_datetime", required=True, description="Last profile update timestamp (UTC ISO-8601)."),
            ColumnSpec("last_intake_date", "iso_date", description="Date of latest quarterly intake (YYYY-MM-DD)."),
            ColumnSpec("next_intake_due", "iso_date", description="Next scheduled quarterly intake date (YYYY-MM-DD)."),
            ColumnSpec(
                "goal",
                "enum",
                required=True,
                enum_values=tuple(g.value for g in Goal),
                description="Primary physique/fitness objective.",
            ),
            ColumnSpec("height_cm", "float", description="Height in centimeters."),
            ColumnSpec("weight_kg", "float", description="Body weight in kilograms."),
            ColumnSpec("neck_cm", "float", description="Neck circumference in cm."),
            ColumnSpec("chest_cm", "float", description="Chest circumference in cm."),
            ColumnSpec("waist_cm", "float", description="Waist circumference in cm."),
            ColumnSpec("hips_cm", "float", description="Hips circumference in cm."),
            ColumnSpec("bicep_left_cm", "float", description="Left flexed bicep circumference in cm."),
            ColumnSpec("bicep_right_cm", "float", description="Right flexed bicep circumference in cm."),
            ColumnSpec("forearm_cm", "float", description="Forearm circumference in cm."),
            ColumnSpec("thigh_cm", "float", description="Thigh circumference in cm."),
            ColumnSpec("calf_cm", "float", description="Calf circumference in cm."),
            ColumnSpec("wrist_cm", "float", description="Wrist circumference in cm (Sandow ratio anchor)."),
            ColumnSpec("hours_per_week", "float", description="Weekly training time budget in hours."),
            ColumnSpec(
                "equipment",
                "enum",
                required=True,
                enum_values=tuple(e.value for e in Equipment),
                description="Available gym equipment tier.",
            ),
            ColumnSpec("isolation_machines_json", "json", description="JSON array of available isolation machines."),
            ColumnSpec("compound_lifts_json", "json", description="JSON array of available/preferred compound lifts."),
            ColumnSpec("sandow_report_json", "json", description="JSON object containing Sandow Grecian Ideal scoring and notes."),
        ),
    ),
    TabName.TRAINING_PLAN: SheetTabSchema(
        tab_name=TabName.TRAINING_PLAN,
        description="Active quarterly exercise split generated from Sandow priorities and user constraints.",
        columns=(
            ColumnSpec("plan_id", "string", required=True, description="UUID identifying the training plan version."),
            ColumnSpec("quarter_label", "string", required=True, description="Quarter tag, e.g. 2026-Q4."),
            ColumnSpec("created_at", "iso_datetime", required=True, description="Plan creation timestamp (UTC ISO-8601)."),
            ColumnSpec("day_name", "string", required=True, description="Split day label, e.g. Day 1 — Upper Symmetry."),
            ColumnSpec("exercise_name", "string", required=True, description="Exercise name."),
            ColumnSpec(
                "category",
                "enum",
                required=True,
                enum_values=tuple(c.value for c in ExerciseCategory),
                description="Compound or isolation movement classification.",
            ),
            ColumnSpec("target_muscles_csv", "csv", required=True, description="Comma-separated canonical muscle IDs."),
            ColumnSpec("sets", "int", required=True, description="Prescribed working sets."),
            ColumnSpec("reps_range", "string", required=True, description="Target rep range, e.g. 8-12."),
            ColumnSpec("rest_seconds", "int", required=True, description="Recommended rest period in seconds."),
            ColumnSpec("notes", "string", description="Execution cues and Sandow proportion rationale."),
        ),
    ),
    TabName.LIFT_LOGS: SheetTabSchema(
        tab_name=TabName.LIFT_LOGS,
        description="Append-only per-set workout execution history.",
        columns=(
            ColumnSpec("log_id", "string", required=True, description="UUID for this set record."),
            ColumnSpec("timestamp_iso", "iso_datetime", required=True, description="Completion timestamp (UTC ISO-8601)."),
            ColumnSpec("session_id", "string", required=True, description="Workout session identifier."),
            ColumnSpec("exercise_name", "string", required=True, description="Exercise performed."),
            ColumnSpec("muscle_group_primary", "string", required=True, description="Primary canonical muscle group targeted."),
            ColumnSpec("muscle_groups_secondary_csv", "csv", description="Secondary canonical muscle groups targeted."),
            ColumnSpec("set_number", "int", required=True, description="1-based working set index."),
            ColumnSpec("reps", "int", required=True, description="Completed repetitions."),
            ColumnSpec("weight_kg", "float", required=True, description="Load lifted in kilograms."),
            ColumnSpec("rpe", "float", description="Rate of Perceived Exertion (1.0-10.0)."),
            ColumnSpec("rest_seconds_taken", "int", description="Measured rest duration in seconds."),
            ColumnSpec("notes", "string", description="Optional set notes."),
        ),
    ),
    TabName.NUTRITION_LOGS: SheetTabSchema(
        tab_name=TabName.NUTRITION_LOGS,
        description="Append-only meal macro entries estimated from photos or text descriptions.",
        columns=(
            ColumnSpec("entry_id", "string", required=True, description="UUID for this nutrition entry."),
            ColumnSpec("timestamp_iso", "iso_datetime", required=True, description="Meal timestamp (UTC ISO-8601)."),
            ColumnSpec("meal_type", "string", required=True, description="breakfast|lunch|dinner|snack|pre_workout|post_workout."),
            ColumnSpec(
                "input_mode",
                "enum",
                required=True,
                enum_values=tuple(m.value for m in NutritionInputMode),
                description="Whether the meal was logged via photo or text.",
            ),
            ColumnSpec("description", "string", required=True, description="Concise meal description."),
            ColumnSpec("calories", "float", required=True, description="Estimated energy in kcal."),
            ColumnSpec("protein_g", "float", required=True, description="Estimated protein in grams."),
            ColumnSpec("carbs_g", "float", required=True, description="Estimated carbohydrates in grams."),
            ColumnSpec("fat_g", "float", required=True, description="Estimated total fat in grams."),
            ColumnSpec("fiber_g", "float", description="Estimated dietary fiber in grams."),
            ColumnSpec("confidence", "float", description="Model confidence score (0.0-1.0)."),
            ColumnSpec("raw_ai_json", "json", description="Structured AI macro breakdown JSON (never includes base64 image)."),
        ),
    ),
    TabName.BODY_MEASUREMENTS: SheetTabSchema(
        tab_name=TabName.BODY_MEASUREMENTS,
        description="Historical anthropometric measurements, Drive photo IDs, and Sandow score snapshots.",
        columns=(
            ColumnSpec("entry_id", "string", required=True, description="UUID for this measurement snapshot."),
            ColumnSpec("date_iso", "iso_date", required=True, description="Measurement date (YYYY-MM-DD)."),
            ColumnSpec("weight_kg", "float", description="Body weight in kilograms."),
            ColumnSpec("neck_cm", "float", description="Neck circumference in cm."),
            ColumnSpec("chest_cm", "float", description="Chest circumference in cm."),
            ColumnSpec("waist_cm", "float", description="Waist circumference in cm."),
            ColumnSpec("hips_cm", "float", description="Hips circumference in cm."),
            ColumnSpec("bicep_cm", "float", description="Average flexed bicep circumference in cm."),
            ColumnSpec("forearm_cm", "float", description="Forearm circumference in cm."),
            ColumnSpec("thigh_cm", "float", description="Thigh circumference in cm."),
            ColumnSpec("calf_cm", "float", description="Calf circumference in cm."),
            ColumnSpec("photo_drive_file_id", "string", description="Private Google Drive file ID for physique check-in photo."),
            ColumnSpec("sandow_score_json", "json", description="Serialized Sandow proportion score and per-part deltas."),
        ),
    ),
    TabName.ANALYTICS_SNAPSHOTS: SheetTabSchema(
        tab_name=TabName.ANALYTICS_SNAPSHOTS,
        description="Multi-horizon AI coaching narratives, recommendations, and KPI snapshots.",
        columns=(
            ColumnSpec("snapshot_id", "string", required=True, description="UUID for this analytics snapshot."),
            ColumnSpec("generated_at", "iso_datetime", required=True, description="Generation timestamp (UTC ISO-8601)."),
            ColumnSpec(
                "horizon",
                "enum",
                required=True,
                enum_values=tuple(h.value for h in AnalyticsHorizon),
                description="Time horizon analyzed.",
            ),
            ColumnSpec("summary_md", "string", required=True, description="Markdown coaching narrative."),
            ColumnSpec("recommendations_json", "json", required=True, description="JSON list of prioritized action items."),
            ColumnSpec("metrics_json", "json", required=True, description="JSON object of aggregated metrics and heatmaps."),
        ),
    ),
    TabName.LOGS: SheetTabSchema(
        tab_name=TabName.LOGS,
        description="Structured audit and observability logs (user-local and optional central _Logs mirror).",
        columns=(
            ColumnSpec("timestamp_iso", "iso_datetime", required=True, description="Log event timestamp (UTC ISO-8601)."),
            ColumnSpec(
                "level",
                "enum",
                required=True,
                enum_values=tuple(lvl.value for lvl in LogLevel),
                description="Severity level.",
            ),
            ColumnSpec(
                "component",
                "enum",
                required=True,
                enum_values=tuple(c.value for c in LogComponent),
                description="Originating subsystem.",
            ),
            ColumnSpec("user_hash", "string", required=True, description="16-char SHA-256 hex prefix of normalized user email."),
            ColumnSpec("action", "string", required=True, description="Structured action key, e.g. intake.evaluate."),
            ColumnSpec("correlation_id", "string", required=True, description="End-to-end request correlation UUID."),
            ColumnSpec("duration_ms", "int", description="Elapsed operation latency in milliseconds."),
            ColumnSpec("status", "string", required=True, description="Outcome status: ok|error|unauthorized|validation_error."),
            ColumnSpec("message", "string", required=True, description="Redacted event summary message."),
            ColumnSpec("metadata_json", "json", description="Redacted JSON metadata object."),
        ),
    ),
}


def get_tab_headers(tab: TabName | str) -> list[str]:
    """Return the exact ordered column headers for a tab."""
    tab_enum = tab if isinstance(tab, TabName) else TabName(tab)
    return SHEET_SCHEMAS[tab_enum].headers


def validate_row_dict(tab: TabName | str, row: dict[str, Any]) -> list[str]:
    """Validate a dictionary against a tab schema and return a list of errors."""
    tab_enum = tab if isinstance(tab, TabName) else TabName(tab)
    schema = SHEET_SCHEMAS[tab_enum]
    col_map = schema.column_map()
    errors: list[str] = []

    unknown_keys = set(row.keys()) - set(col_map.keys())
    if unknown_keys:
        errors.append(f"Unknown columns for {tab_enum.value}: {sorted(unknown_keys)}")

    for col in schema.columns:
        val = row.get(col.name)
        is_empty = val is None or (isinstance(val, str) and val.strip() == "")
        if col.required and is_empty:
            errors.append(f"Missing required column '{col.name}' in {tab_enum.value}")
            continue
        if is_empty:
            continue
        if col.enum_values and str(val) not in col.enum_values:
            errors.append(
                f"Invalid value '{val}' for '{col.name}' in {tab_enum.value}; "
                f"expected one of {list(col.enum_values)}"
            )
        if col.data_type == "json" and isinstance(val, str):
            try:
                json.loads(val)
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid JSON string in '{col.name}': {exc.msg}")
    return errors


def dict_to_row(tab: TabName | str, data: dict[str, Any]) -> list[Any]:
    """Serialize a record dictionary into an ordered Google Sheets row list."""
    tab_enum = tab if isinstance(tab, TabName) else TabName(tab)
    schema = SHEET_SCHEMAS[tab_enum]
    row: list[Any] = []
    for col in schema.columns:
        val = data.get(col.name, "")
        if val is None:
            row.append("")
        elif col.data_type == "json" and not isinstance(val, str):
            row.append(json.dumps(val, ensure_ascii=False, separators=(",", ":")))
        elif col.data_type == "csv" and isinstance(val, (list, tuple)):
            row.append(",".join(str(item).strip() for item in val if str(item).strip()))
        else:
            row.append(val)
    return row


def row_to_dict(tab: TabName | str, values: list[Any]) -> dict[str, Any]:
    """Deserialize an ordered Google Sheets row list into a keyed dictionary."""
    headers = get_tab_headers(tab)
    padded = list(values) + [""] * max(0, len(headers) - len(values))
    return dict(zip(headers, padded[: len(headers)]))


def export_schemas_dict() -> dict[str, Any]:
    """Export all 7 tab schemas and canonical muscle groups as JSON-safe dict."""
    return {
        "schema_version": "1.0.0",
        "canonical_muscle_groups": list(CANONICAL_MUSCLE_GROUPS),
        "tabs": {tab.value: schema.to_dict() for tab, schema in SHEET_SCHEMAS.items()},
    }
