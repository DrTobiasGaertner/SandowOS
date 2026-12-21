"""Strict Pydantic v2 request and response schemas for SandowOS FastAPI backend."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.tools.sheet_schemas import (
    Equipment,
    ExerciseCategory,
    Goal,
    LogComponent,
    LogLevel,
)


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Shared Anthropometrics & Training Plan
# ---------------------------------------------------------------------------


class BodyMeasurementsInput(StrictBaseModel):
    height_cm: float | None = Field(default=None, gt=80, lt=260)
    weight_kg: float | None = Field(default=None, gt=25, lt=350)
    wrist_cm: float | None = Field(default=None, gt=10, lt=30)
    neck_cm: float | None = Field(default=None, gt=20, lt=80)
    chest_cm: float | None = Field(default=None, gt=50, lt=200)
    waist_cm: float | None = Field(default=None, gt=40, lt=200)
    hips_cm: float | None = Field(default=None, gt=50, lt=200)
    bicep_left_cm: float | None = Field(default=None, gt=15, lt=80)
    bicep_right_cm: float | None = Field(default=None, gt=15, lt=80)
    bicep_cm: float | None = Field(default=None, gt=15, lt=80)
    forearm_cm: float | None = Field(default=None, gt=12, lt=60)
    thigh_cm: float | None = Field(default=None, gt=25, lt=120)
    calf_cm: float | None = Field(default=None, gt=20, lt=80)


class TrainingPlanExercise(BaseModel):
    day_name: str = Field(..., min_length=1, max_length=80)
    exercise_name: str = Field(..., min_length=1, max_length=120)
    category: ExerciseCategory
    target_muscles_csv: str = Field(..., min_length=1, max_length=200)
    sets: int = Field(..., ge=1, le=12)
    reps_range: str = Field(..., min_length=1, max_length=32)
    rest_seconds: int = Field(..., ge=15, le=600)
    notes: str = Field(default="", max_length=500)


# ---------------------------------------------------------------------------
# 1. Conversational Intake (/v1/intake/chat)
# ---------------------------------------------------------------------------


class IntakeChatRequest(StrictBaseModel):
    session_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=4000)
    collected_state: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional client-side intake state snapshot to merge into session state.",
    )
    sandow_assessment: dict[str, Any] | None = Field(
        default=None,
        description="Optional prior Sandow vision/ratio assessment to inform training priorities.",
    )
    quarter_label: str | None = Field(default=None, max_length=24)


class IntakeChatResponse(BaseModel):
    correlation_id: str
    session_id: str
    assistant_reply: str
    collected_state: dict[str, Any]
    missing_fields: list[str]
    is_complete: bool
    plan_id: str | None = None
    quarter_label: str | None = None
    next_intake_due: str | None = None
    sandow_report: dict[str, Any] | None = None
    training_plan: list[TrainingPlanExercise] | None = None


# ---------------------------------------------------------------------------
# 2. Sandow Assessment (/v1/intake/sandow-assess)
# ---------------------------------------------------------------------------


class SandowAssessmentRequest(StrictBaseModel):
    image_base64: str | None = Field(
        default=None,
        min_length=32,
        description="Optional base64-encoded physique check-in photo (JPEG/PNG/WEBP). Never logged.",
    )
    mime_type: str = Field(default="image/jpeg", pattern=r"^image/(jpeg|png|webp)$")
    goal: Goal | None = None
    pose_note: str | None = Field(default=None, max_length=300)
    height_cm: float | None = Field(default=None, gt=80, lt=260)
    weight_kg: float | None = Field(default=None, gt=25, lt=350)
    wrist_cm: float | None = Field(default=None, gt=10, lt=30)
    measurements: BodyMeasurementsInput | None = None

    @model_validator(mode="after")
    def require_photo_or_measurement(self) -> SandowAssessmentRequest:
        has_nested = self.measurements is not None and any(
            v is not None for v in self.measurements.model_dump().values()
        )
        has_top = any(v is not None for v in (self.height_cm, self.weight_kg, self.wrist_cm))
        if not self.image_base64 and not has_nested and not has_top:
            raise ValueError(
                "Provide at least one measurement (wrist_cm, height_cm, or measurements) or an image_base64 photo."
            )
        return self

    def merged_measurements(self) -> dict[str, float | None]:
        base = self.measurements.model_dump() if self.measurements else {}
        for key in ("height_cm", "weight_kg", "wrist_cm"):
            top_val = getattr(self, key)
            if top_val is not None:
                base[key] = top_val
        return base


class SandowRatioRow(BaseModel):
    body_part: str
    actual_cm: float | None = None
    ideal_cm: float
    diff_cm: float | None = None
    pct_of_ideal: float | None = None
    priority_rank: int | None = None
    status: str
    score: float | None = None
    target_muscles: list[str] = Field(default_factory=list)


class SandowAssessmentResponse(BaseModel):
    correlation_id: str
    harmony_score: float | None = None
    anchor: dict[str, Any]
    v_taper_ratio: float | None = None
    bicep_symmetry: dict[str, Any]
    comparison_table: list[SandowRatioRow]
    lagging_areas: list[str]
    recommended_focus_muscles: list[str]
    mannequin_status: dict[str, str] = Field(default_factory=dict)
    visual_assessment_md: str | None = None
    symmetry_observations: list[str] = Field(default_factory=list)
    posture_cues: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    disclaimer: str


# ---------------------------------------------------------------------------
# 3. Nutrition Estimator (/v1/nutrition/estimate)
# ---------------------------------------------------------------------------


class NutritionEstimateRequest(StrictBaseModel):
    meal_type: str = Field(default="lunch", min_length=1, max_length=32)
    text_description: str | None = Field(default=None, max_length=2000)
    image_base64: str | None = Field(
        default=None,
        min_length=32,
        description="Optional base64-encoded meal photo (JPEG/PNG/WEBP). Never logged.",
    )
    mime_type: str = Field(default="image/jpeg", pattern=r"^image/(jpeg|png|webp)$")
    user_goal: Goal | None = None

    @field_validator("text_description")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def require_text_or_photo(self) -> NutritionEstimateRequest:
        if not self.text_description and not self.image_base64:
            raise ValueError("Provide text_description, image_base64, or both.")
        return self


class DetectedFoodItem(BaseModel):
    name: str
    portion: str
    calories: float = Field(ge=0.0)
    protein_g: float = Field(ge=0.0)
    carbs_g: float = Field(ge=0.0)
    fat_g: float = Field(ge=0.0)
    fiber_g: float = Field(default=0.0, ge=0.0)


class NutritionEstimateResponse(BaseModel):
    correlation_id: str
    meal_type: str
    input_mode: str  # "photo" | "text"
    description: str
    detected_items: list[DetectedFoodItem] = Field(default_factory=list)
    total_calories: float = Field(ge=0.0)
    protein_g: float = Field(ge=0.0)
    carbs_g: float = Field(ge=0.0)
    fat_g: float = Field(ge=0.0)
    fiber_g: float = Field(ge=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    assumptions: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 4. Longitudinal Analytics Coach (/v1/analytics/assess)
# ---------------------------------------------------------------------------


class AnalyticsAssessRequest(StrictBaseModel):
    current_goal: Goal
    lifts_summary: dict[str, Any] = Field(
        default_factory=dict,
        description="Aggregated training volume, e1RM trends, muscle frequency, adherence, or raw lift_logs.",
    )
    nutrition_summary: dict[str, Any] = Field(
        default_factory=dict,
        description="Aggregated nutrition averages vs goal, adherence, or raw nutrition_logs.",
    )
    measurements_history: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Chronological BodyMeasurements entries.",
    )
    profile_context: dict[str, Any] = Field(default_factory=dict)


class HorizonAssessment(BaseModel):
    horizon_label: str
    window_description: str
    status: str  # "on_track" | "needs_adjustment" | "plateau_risk" | "insufficient_data"
    summary_md: str
    highlights: list[str] = Field(default_factory=list)


class AnalyticsActionItem(BaseModel):
    priority: str  # "high" | "medium" | "low"
    category: str  # "training" | "nutrition" | "recovery" | "measurements"
    title: str
    action: str
    rationale: str = ""


class AnalyticsAssessResponse(BaseModel):
    correlation_id: str
    snapshot_id: str
    generated_at: str
    current_goal: Goal
    short_term: HorizonAssessment
    mid_term: HorizonAssessment
    long_term: HorizonAssessment
    key_trends: list[str] = Field(default_factory=list)
    plateau_warnings: list[str] = Field(default_factory=list)
    next_week_adjustments: list[str] = Field(default_factory=list)
    action_items: list[AnalyticsActionItem] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 5. Central Log Ingestion (/v1/logs/ingest)
# ---------------------------------------------------------------------------


class ClientLogEntry(StrictBaseModel):
    timestamp_iso: str | None = None
    level: LogLevel = LogLevel.INFO
    component: LogComponent = LogComponent.APPS_SCRIPT
    action: str = Field(..., min_length=1, max_length=120)
    correlation_id: str | None = Field(default=None, max_length=64)
    duration_ms: int = Field(default=0, ge=0)
    status: str = Field(default="ok", max_length=32)
    message: str = Field(..., max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LogsIngestRequest(StrictBaseModel):
    entries: list[ClientLogEntry] = Field(..., min_length=1, max_length=200)


class LogsIngestResponse(BaseModel):
    correlation_id: str
    accepted: int
    mirrored_to_central_sheet: bool
