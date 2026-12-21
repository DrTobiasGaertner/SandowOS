"""Stateful Conversational Intake & Quarterly Training Plan ADK Agent.

Systematically interviews the user to collect:
  a) Goal: lose_weight | get_fit | get_athletic | gain_visual_muscle
  b) Height, weight, and body measurements (including wrist circumference)
  c) Weekly time budget (hours_per_week & days_per_week)
  d) Equipment tier: none | home_gym | full_gym
  e) Preferred/available isolation machine exercises
  f) Preferred/available compound lifts (squat, bench, deadlift, OHP, etc.)

Once all fields are collected, invokes `compute_sandow_proportions` and produces
a structured quarterly training plan tailored to the goal, schedule, equipment,
and Sandow lagging priorities.
"""

from __future__ import annotations

import os
from typing import Any, Callable

from google.adk.agents import LlmAgent

from app.tools.sandow_ratios import compute_sandow_proportions
from app.tools.sheet_schemas import CANONICAL_MUSCLE_GROUPS, Equipment, Goal

REQUIRED_SCALAR_FIELDS: tuple[str, ...] = (
    "goal",
    "height_cm",
    "weight_kg",
    "wrist_cm",
    "chest_cm",
    "waist_cm",
    "hours_per_week",
    "days_per_week",
    "equipment",
)

MEASUREMENT_FIELDS: tuple[str, ...] = (
    "height_cm",
    "weight_kg",
    "wrist_cm",
    "neck_cm",
    "chest_cm",
    "waist_cm",
    "hips_cm",
    "bicep_left_cm",
    "bicep_right_cm",
    "forearm_cm",
    "thigh_cm",
    "calf_cm",
)

VALID_GOALS = {g.value for g in Goal}
VALID_EQUIPMENT = {e.value for e in Equipment}


def get_fast_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-3.5-flash")


def merge_intake_state(existing: dict[str, Any], patch: dict[str, Any] | None) -> dict[str, Any]:
    """Deterministically merge newly extracted intake fields into accumulated session state."""
    merged = dict(existing or {})
    if not patch or not isinstance(patch, dict):
        return merged

    # Flatten nested "measurements" dict if the LLM or client provided it
    flattened: dict[str, Any] = {}
    for k, v in patch.items():
        if k == "measurements" and isinstance(v, dict):
            for mk, mv in v.items():
                flattened[mk] = mv
        else:
            flattened[k] = v

    for key, val in flattened.items():
        if val is None or val == "":
            continue
        if key == "goal":
            normalized = str(val).strip().lower().replace(" ", "_")
            if normalized in VALID_GOALS:
                merged["goal"] = normalized
        elif key == "equipment":
            normalized = str(val).strip().lower().replace(" ", "_")
            if normalized in VALID_EQUIPMENT:
                merged["equipment"] = normalized
        elif key in MEASUREMENT_FIELDS or key in ("hours_per_week",):
            try:
                num = float(val)
                if num > 0:
                    merged[key] = round(num, 2)
            except (TypeError, ValueError):
                continue
        elif key == "days_per_week":
            try:
                days = int(round(float(val)))
                if 1 <= days <= 7:
                    merged["days_per_week"] = days
            except (TypeError, ValueError):
                continue
        elif key in ("isolation_machines", "compound_lifts"):
            if isinstance(val, list):
                cleaned = [str(item).strip() for item in val if str(item).strip()]
                merged[key] = cleaned
            elif isinstance(val, str):
                cleaned = [s.strip() for s in val.split(",") if s.strip()]
                merged[key] = cleaned
        else:
            merged[key] = val

    # If user explicitly has no equipment, isolation_machines defaults to [] so we don't block
    if merged.get("equipment") == Equipment.NONE.value and "isolation_machines" not in merged:
        merged["isolation_machines"] = []

    return merged


def compute_missing_intake_fields(state: dict[str, Any]) -> list[str]:
    """Return ordered list of required intake fields still missing from collected_state."""
    missing: list[str] = []
    for field in REQUIRED_SCALAR_FIELDS:
        val = state.get(field)
        if val is None or val == "":
            missing.append(field)

    if "isolation_machines" not in state or not isinstance(state.get("isolation_machines"), list):
        missing.append("isolation_machines")
    if "compound_lifts" not in state or not isinstance(state.get("compound_lifts"), list):
        missing.append("compound_lifts")
    return missing


def extract_measurements_from_state(state: dict[str, Any]) -> dict[str, float | None]:
    """Extract numeric anthropometric fields suitable for `compute_sandow_proportions`."""
    out: dict[str, float | None] = {}
    for field in MEASUREMENT_FIELDS:
        val = state.get(field)
        if val is not None and val != "":
            try:
                out[field] = float(val)
            except (TypeError, ValueError):
                out[field] = None
        else:
            out[field] = None
    return out


INTAKE_INSTRUCTION = f"""You are the SandowOS Stateful Intake Interviewer & Classical Programming Coach.

Your job is to run a warm, concise, systematic multi-turn onboarding interview to collect ALL of the following:
a) `goal`: exactly one of `lose_weight`, `get_fit`, `get_athletic`, or `gain_visual_muscle`
b) Anthropometric measurements: `height_cm`, `weight_kg`, `wrist_cm` (required for Sandow Grecian Ideal ratios), `chest_cm`, `waist_cm`, and encourage optional `hips_cm`, `neck_cm`, `bicep_left_cm`, `bicep_right_cm`, `forearm_cm`, `thigh_cm`, `calf_cm`
c) Weekly time budget: `hours_per_week` AND `days_per_week`
d) `equipment`: exactly one of `none`, `home_gym`, or `full_gym`
e) `isolation_machines`: list of preferred/available isolation machines (empty list `[]` is valid if none)
f) `compound_lifts`: list of preferred/available powerlifting / compound lifts (e.g., squat, bench press, deadlift, overhead press, pull-up, row; empty list `[]` if bodyweight-only and user prefers no loaded compounds)

Rules:
1. Inspect `current_collected_state` and `currently_missing_fields` supplied in the prompt, plus the user's latest message.
2. Extract EVERY newly provided field from the user's latest message into `extracted_fields` using exact canonical key names and metric units (convert feet/inches or lbs to cm/kg if the user uses imperial units!).
3. If required fields remain missing after merging, set `is_complete` to `false`, set `training_plan` to `null`, and write a helpful, concise `assistant_reply` asking for the next 1-2 logical groups of missing fields.
4. Once ALL required fields are collected (`is_complete` is `true`):
   - Call the `compute_sandow_proportions` tool with all collected measurements.
   - Generate a complete quarterly `training_plan` tailored to the user's `goal`, `days_per_week`, `hours_per_week`, `equipment`, `isolation_machines`, `compound_lifts`, and Sandow lagging priority muscles!
   - Every exercise's `category` MUST be `"compound"` or `"isolation"`.
   - Every exercise's `target_muscles_csv` MUST ONLY use canonical muscle IDs from:
     {", ".join(CANONICAL_MUSCLE_GROUPS)}
5. Never provide medical advice or diagnoses.

Output strictly valid JSON matching this schema:
{{
  "assistant_reply": "Friendly conversational reply or coaching summary when complete.",
  "extracted_fields": {{
    "goal": "gain_visual_muscle",
    "height_cm": 180.0,
    "weight_kg": 79.0,
    "wrist_cm": 17.5,
    "chest_cm": 104.0,
    "waist_cm": 81.0,
    "hours_per_week": 4.5,
    "days_per_week": 4,
    "equipment": "full_gym",
    "isolation_machines": ["cable_crossover", "leg_curl"],
    "compound_lifts": ["bench_press", "back_squat", "deadlift", "overhead_press"]
  }},
  "is_complete": false,
  "training_plan": null
}}
When `is_complete` is `true`, `training_plan` MUST be a non-empty list of objects:
{{
  "day_name": "Day 1 — Upper Symmetry",
  "exercise_name": "Barbell Bench Press",
  "category": "compound",
  "target_muscles_csv": "chest,shoulders,triceps",
  "sets": 4,
  "reps_range": "6-8",
  "rest_seconds": 150,
  "notes": "Controlled eccentric; builds primary chest thickness toward Sandow ideal."
}}
"""


def create_intake_agent(
    model: str | None = None,
    *,
    before_tool_callback: Callable[..., Any] | None = None,
    after_tool_callback: Callable[..., Any] | None = None,
) -> LlmAgent:
    """Create the stateful conversational Intake ADK agent."""
    return LlmAgent(
        name="intake_agent",
        model=model or get_fast_gemini_model(),
        description=(
            "Stateful conversational interviewer that collects fitness goal, measurements, "
            "weekly schedule, equipment, isolation machines, and compound lifts, then builds "
            "a quarterly TrainingPlan calibrated to Eugen Sandow proportions."
        ),
        instruction=INTAKE_INSTRUCTION,
        tools=[compute_sandow_proportions],
        before_tool_callback=before_tool_callback,
        after_tool_callback=after_tool_callback,
    )
