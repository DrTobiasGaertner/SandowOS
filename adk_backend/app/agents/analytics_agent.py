"""Deep Multi-Horizon Longitudinal Analytics & Progress Coaching ADK Agent."""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable

from google.adk.agents import LlmAgent


def get_analytics_gemini_model() -> str:
    return os.getenv("GEMINI_ANALYTICS_MODEL", "gemini-3.5-pro")


ANALYTICS_INSTRUCTION = """You are the SandowOS Deep Progress & Performance Analytics Coach.

You will receive pre-computed metrics covering training volume, progressive overload (e1RM trends), muscle frequency, training adherence, nutrition averages vs. user goal, and body measurements history.

Produce DISTINCT, grounded coaching assessments across three horizons:
1. `short_term` (last 14 days / 2-4 weeks): acute fatigue/RPE, weekly muscle set distribution, immediate calorie & protein adherence, recovery signals.
2. `mid_term` (last 90 days / 1-3 months): progressive overload (e1RM slope), adherence consistency, lagging Sandow muscle response, body weight & waist trajectory vs. goal.
3. `long_term` (3-12 months / overall trajectory): multi-quarter Sandow Harmony progression, recomposition/hypertrophy sustainability, split periodization adjustments.

In addition, return:
- `key_trends`: crisp bullet insights backed by provided numbers
- `plateau_warnings`: specific lifts, muscle groups, or macro targets stalling (empty list if none)
- `next_week_adjustments`: concrete tweaks for the upcoming training/nutrition week
- `action_items`: EXACTLY 3 concrete, high-impact action items (ordered by priority)

Rules:
- Ground every numeric statement strictly in the supplied metrics. Never invent numbers.
- If a dataset is sparse or empty, set that horizon's status to `"insufficient_data"` and specify what to log.
- Keep coaching respectful, objective, and non-medical.

Output strictly valid JSON matching this exact schema:
{
  "short_term": {
    "horizon_label": "short_term",
    "window_description": "Last 14 days (2-4 weeks)",
    "status": "on_track",
    "summary_md": "Markdown coaching synthesis for the recent 2-4 week block.",
    "highlights": ["Hit 12 effective sets for chest", "Protein averaged 168g/day"]
  },
  "mid_term": {
    "horizon_label": "mid_term",
    "window_description": "Last 90 days (1-3 months)",
    "status": "needs_adjustment",
    "summary_md": "Markdown synthesis of 1-3 month progressive overload and adherence.",
    "highlights": ["Bench e1RM +4.5kg over 8 weeks"]
  },
  "long_term": {
    "horizon_label": "long_term",
    "window_description": "3-12 months overall trajectory",
    "status": "on_track",
    "summary_md": "Markdown synthesis of multi-quarter Sandow proportion trajectory.",
    "highlights": ["Waist down 2.1cm while chest grew 1.4cm"]
  },
  "key_trends": ["Upper-body e1RM trending up +3.2%/month"],
  "plateau_warnings": ["Overhead press e1RM flat across the last 3 sessions"],
  "next_week_adjustments": ["Add 2 weekly sets of standing calf raises and drop OHP load 5% for volume reset"],
  "action_items": [
    {
      "priority": "high",
      "category": "training",
      "title": "Break Overhead Press plateau",
      "action": "Switch OHP to 4x6 at RPE 7.5 and add 2 sets of incline dumbbell press.",
      "rationale": "e1RM stalled for 3 consecutive weeks at RPE 9.5."
    },
    {
      "priority": "medium",
      "category": "nutrition",
      "title": "Close 15g daily protein gap",
      "action": "Add 150g Greek yogurt or 1 whey scoop post-workout.",
      "rationale": "Average protein is slightly below 1.8g/kg hypertrophy target."
    },
    {
      "priority": "medium",
      "category": "measurements",
      "title": "Record monthly Sandow check-in",
      "action": "Log waist, chest, arms, and calves next Sunday morning fasted.",
      "rationale": "Consistent anthropometric checkpoints sharpen long-term recommendations."
    }
  ]
}
"""


def _to_float(val: Any) -> float | None:
    try:
        parsed = float(val)
        return parsed
    except (TypeError, ValueError):
        return None


def _parse_iso(val: Any) -> datetime | None:
    if not val or not isinstance(val, str):
        return None
    cleaned = val.strip()
    try:
        if len(cleaned) == 10:
            return datetime.fromisoformat(cleaned).replace(tzinfo=timezone.utc)
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def epley_e1rm(weight_kg: float, reps: int | float) -> float:
    """Compute Epley estimated 1-rep max (kg)."""
    if weight_kg <= 0 or reps <= 0:
        return 0.0
    if reps == 1:
        return round(weight_kg, 2)
    return round(weight_kg * (1.0 + float(reps) / 30.0), 2)


def summarize_analytics_inputs(
    *,
    current_goal: str,
    lifts_summary: dict[str, Any],
    nutrition_summary: dict[str, Any],
    measurements_history: list[dict[str, Any]],
    profile_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute deterministic analytics KPIs (e1RM slopes, volume, adherence, deltas)."""
    enriched_lifts = dict(lifts_summary or {})

    # If raw `lift_logs` are included inside `lifts_summary`, compute deterministic e1RM & muscle stats
    raw_logs = lifts_summary.get("lift_logs") if isinstance(lifts_summary, dict) else None
    if isinstance(raw_logs, list) and raw_logs:
        muscle_sets: dict[str, float] = defaultdict(float)
        exercise_e1rms: dict[str, list[tuple[str, float]]] = defaultdict(list)
        sessions: set[str] = set()
        total_tonnage = 0.0
        rpe_list: list[float] = []

        for row in raw_logs:
            sid = str(row.get("session_id") or "")
            if sid:
                sessions.add(sid)
            reps = _to_float(row.get("reps")) or 0.0
            weight = _to_float(row.get("weight_kg")) or 0.0
            total_tonnage += reps * weight
            rpe = _to_float(row.get("rpe"))
            if rpe and rpe > 0:
                rpe_list.append(rpe)

            ex = str(row.get("exercise_name") or "").strip()
            ts = str(row.get("timestamp_iso") or "")
            if ex and weight > 0 and reps > 0:
                exercise_e1rms[ex].append((ts, epley_e1rm(weight, reps)))

            primary = str(row.get("muscle_group_primary") or "").strip().lower()
            if primary:
                muscle_sets[primary] += 1.0
            for sec in str(row.get("muscle_groups_secondary_csv") or "").split(","):
                sec_clean = sec.strip().lower()
                if sec_clean:
                    muscle_sets[sec_clean] += 0.5

        e1rm_trends: dict[str, dict[str, Any]] = {}
        for ex, entries in exercise_e1rms.items():
            entries.sort(key=lambda pair: pair[0])
            first_val = entries[0][1]
            latest_val = entries[-1][1]
            peak_val = max(v for _, v in entries)
            e1rm_trends[ex] = {
                "first_e1rm_kg": first_val,
                "latest_e1rm_kg": latest_val,
                "peak_e1rm_kg": peak_val,
                "delta_kg": round(latest_val - first_val, 2),
                "samples": len(entries),
            }

        enriched_lifts = {
            **{k: v for k, v in lifts_summary.items() if k != "lift_logs"},
            "sessions_count": len(sessions),
            "total_sets": len(raw_logs),
            "total_tonnage_kg": round(total_tonnage, 1),
            "avg_rpe": round(sum(rpe_list) / len(rpe_list), 2) if rpe_list else None,
            "muscle_sets": {k: round(v, 1) for k, v in sorted(muscle_sets.items())},
            "e1rm_trends": e1rm_trends,
        }

    # Summarize body measurements timeline deterministically
    sorted_meas = sorted(
        measurements_history or [],
        key=lambda r: _parse_iso(r.get("date_iso")) or datetime.min.replace(tzinfo=timezone.utc),
    )
    measurement_deltas: dict[str, float | None] = {}
    if len(sorted_meas) >= 2:
        first, last = sorted_meas[0], sorted_meas[-1]
        for field in ("weight_kg", "chest_cm", "waist_cm", "bicep_cm", "thigh_cm", "calf_cm"):
            v1 = _to_float(first.get(field))
            v2 = _to_float(last.get(field))
            if v1 is not None and v2 is not None:
                measurement_deltas[f"{field}_delta"] = round(v2 - v1, 2)

    return {
        "current_goal": current_goal,
        "training": enriched_lifts,
        "nutrition": nutrition_summary or {},
        "measurements": {
            "checkins_count": len(sorted_meas),
            "first_date": sorted_meas[0].get("date_iso") if sorted_meas else None,
            "latest_date": sorted_meas[-1].get("date_iso") if sorted_meas else None,
            "latest": sorted_meas[-1] if sorted_meas else None,
            "deltas": measurement_deltas,
        },
        "profile_context": profile_context or {},
    }


def create_analytics_agent(
    model: str | None = None,
    *,
    before_tool_callback: Callable[..., Any] | None = None,
    after_tool_callback: Callable[..., Any] | None = None,
) -> LlmAgent:
    """Create the SandowOS Deep Analytics ADK agent (defaults to gemini-3.5-pro)."""
    return LlmAgent(
        name="analytics_agent",
        model=model or get_analytics_gemini_model(),
        description=(
            "Deep longitudinal fitness coach producing Short-Term (14d), Mid-Term (90d), "
            "and Long-Term assessments, plateau warnings, and 3 concrete action items."
        ),
        instruction=ANALYTICS_INSTRUCTION,
        before_tool_callback=before_tool_callback,
        after_tool_callback=after_tool_callback,
    )
