"""Eugen Sandow Grecian Ideal ("golden cut") anthropometric proportion calculator.

Derives classical aesthetic target circumferences from wrist circumference
(with height/frame fallback when wrist_cm is omitted) using the canonical
Sandow / Grecian Ideal multipliers:
  - Target Chest    = 6.50 * wrist
  - Target Hips     = 0.85 * ideal_chest
  - Target Waist    = 0.70 * ideal_chest
  - Target Thigh    = 0.53 * ideal_chest
  - Target Neck     = 0.37 * ideal_chest
  - Target Biceps   = 0.36 * ideal_chest
  - Target Calves   = 0.34 * ideal_chest
  - Target Forearms = 0.29 * ideal_chest

Returns a deterministic comparison table (`actual_cm`, `ideal_cm`, `diff_cm`,
`pct_of_ideal`, `priority_rank`, `status`, `target_muscles`) plus lagging areas,
recommended focus muscles, bilateral symmetry, V-taper, and Sandow Harmony Score.
"""

from __future__ import annotations

from typing import Any

WRIST_TO_CHEST_MULTIPLIER = 6.5
HEIGHT_TO_WRIST_FALLBACK_RATIO = 0.1045  # Reference adult wrist ~10.45% of standing height
DEFAULT_WRIST_CM = 17.5

# Exact Grecian Ideal multipliers relative to Target Chest
IDEAL_CHEST_MULTIPLIERS: dict[str, float] = {
    "chest": 1.00,
    "hips": 0.85,
    "waist": 0.70,
    "thigh": 0.53,
    "neck": 0.37,
    "biceps": 0.36,
    "calves": 0.34,
    "forearms": 0.29,
}

# Mapping from Sandow body part to canonical SandowOS muscle group IDs
PART_TO_MUSCLES: dict[str, list[str]] = {
    "chest": ["chest", "upper_back", "lats"],
    "hips": ["glutes"],
    "waist": ["abs"],
    "thigh": ["quads", "hamstrings"],
    "neck": ["neck", "traps"],
    "biceps": ["biceps", "triceps"],
    "calves": ["calves"],
    "forearms": ["forearms"],
}

SANDOW_DISCLAIMER = (
    "SandowOS Grecian Ideal ratios and visual proportion feedback are aesthetic fitness "
    "estimations intended for training prioritization only—not medical, diagnostic, or "
    "clinical health advice."
)


def _safe_positive(value: float | int | None) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _classify_frame_size(height_cm: float | None, wrist_cm: float) -> str:
    """Estimate skeletal frame category using height-to-wrist r-value."""
    if not height_cm or height_cm <= 0:
        return "medium"
    r_val = height_cm / wrist_cm
    if r_val > 10.4:
        return "small"
    if r_val < 9.6:
        return "large"
    return "medium"


def compute_sandow_proportions(
    height_cm: float | None = None,
    weight_kg: float | None = None,
    wrist_cm: float | None = None,
    neck_cm: float | None = None,
    chest_cm: float | None = None,
    waist_cm: float | None = None,
    hips_cm: float | None = None,
    bicep_left_cm: float | None = None,
    bicep_right_cm: float | None = None,
    bicep_cm: float | None = None,
    forearm_cm: float | None = None,
    thigh_cm: float | None = None,
    calf_cm: float | None = None,
) -> dict[str, Any]:
    """Calculate Eugen Sandow Grecian Ideal proportions and deterministic priority table.

    Exposed directly as a Google ADK Function Tool for intake and vision agents.

    Args:
        height_cm: Standing height in centimeters.
        weight_kg: Body weight in kilograms.
        wrist_cm: Wrist circumference in centimeters (primary Grecian Ideal anchor).
        neck_cm: Neck circumference in centimeters.
        chest_cm: Chest circumference in centimeters.
        waist_cm: Waist circumference in centimeters.
        hips_cm: Hip circumference in centimeters.
        bicep_left_cm: Left flexed bicep circumference in centimeters.
        bicep_right_cm: Right flexed bicep circumference in centimeters.
        bicep_cm: Average flexed bicep circumference in centimeters (used if left/right omitted).
        forearm_cm: Forearm circumference in centimeters.
        thigh_cm: Thigh circumference in centimeters.
        calf_cm: Calf circumference in centimeters.

    Returns:
        Deterministic Sandow report dictionary including `comparison_table`,
        `harmony_score`, `lagging_areas`, `recommended_focus_muscles`,
        `bicep_symmetry`, `v_taper_ratio`, `mannequin_status`, and `disclaimer`.
    """
    h = _safe_positive(height_cm)
    w = _safe_positive(weight_kg)
    wrist = _safe_positive(wrist_cm)

    anchor_source = "wrist_cm"
    if wrist is None:
        if h is not None:
            wrist = round(h * HEIGHT_TO_WRIST_FALLBACK_RATIO, 2)
            anchor_source = "estimated_from_height_cm"
        else:
            wrist = DEFAULT_WRIST_CM
            anchor_source = "default_reference_17.5cm"

    ideal_chest = wrist * WRIST_TO_CHEST_MULTIPLIER
    ideal_targets = {
        part: round(ideal_chest * mult, 2)
        for part, mult in IDEAL_CHEST_MULTIPLIERS.items()
    }

    bl = _safe_positive(bicep_left_cm)
    br = _safe_positive(bicep_right_cm)
    avg_bicep = _safe_positive(bicep_cm)
    if bl is not None and br is not None:
        avg_bicep = round((bl + br) / 2.0, 2)
    elif bl is not None:
        avg_bicep = round(bl, 2)
    elif br is not None:
        avg_bicep = round(br, 2)

    actuals: dict[str, float | None] = {
        "chest": _safe_positive(chest_cm),
        "hips": _safe_positive(hips_cm),
        "waist": _safe_positive(waist_cm),
        "thigh": _safe_positive(thigh_cm),
        "neck": _safe_positive(neck_cm),
        "biceps": avg_bicep,
        "calves": _safe_positive(calf_cm),
        "forearms": _safe_positive(forearm_cm),
    }

    raw_rows: list[dict[str, Any]] = []
    ranking_candidates: list[tuple[float, float, str]] = []
    part_scores: list[float] = []

    for part, ideal_val in ideal_targets.items():
        actual_val = actuals[part]
        muscles = PART_TO_MUSCLES[part]

        if actual_val is None:
            raw_rows.append(
                {
                    "body_part": part,
                    "actual_cm": None,
                    "ideal_cm": ideal_val,
                    "diff_cm": None,
                    "pct_of_ideal": None,
                    "priority_rank": None,
                    "status": "unmeasured",
                    "score": None,
                    "target_muscles": muscles,
                }
            )
            continue

        actual_rounded = round(actual_val, 2)
        diff_cm = round(actual_rounded - ideal_val, 2)
        pct_of_ideal = round((actual_rounded / ideal_val) * 100.0, 1)
        rel_error = abs(actual_rounded - ideal_val) / ideal_val

        if part == "waist":
            # Waist above ideal is prioritized for trimming; leaner than ideal is penalized lightly
            priority_gap = max(0.0, (actual_rounded - ideal_val) / ideal_val)
            effective_err = rel_error * 0.45 if actual_rounded < ideal_val else rel_error
            if pct_of_ideal > 103.5:
                status = "above_ideal_trim"
            elif pct_of_ideal < 94.0:
                status = "leaner_than_ideal"
            else:
                status = "on_target"
        else:
            priority_gap = max(0.0, (ideal_val - actual_rounded) / ideal_val)
            effective_err = rel_error
            if pct_of_ideal < 95.0:
                status = "lagging"
            elif pct_of_ideal > 105.0:
                status = "dominant"
            else:
                status = "on_target"

        score = round(max(0.0, min(100.0, 100.0 * (1.0 - effective_err * 2.2))), 1)
        part_scores.append(score)

        # Higher priority_gap -> higher priority (rank 1). Tie-break by lower pct_of_ideal then name.
        tie_metric = -pct_of_ideal if part == "waist" else pct_of_ideal
        ranking_candidates.append((-priority_gap, tie_metric, part))

        raw_rows.append(
            {
                "body_part": part,
                "actual_cm": actual_rounded,
                "ideal_cm": ideal_val,
                "diff_cm": diff_cm,
                "pct_of_ideal": pct_of_ideal,
                "priority_rank": None,
                "status": status,
                "score": score,
                "target_muscles": muscles,
            }
        )

    # Assign deterministic 1..N priority_rank across all measured parts
    ranking_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    rank_lookup = {part: idx + 1 for idx, (_, _, part) in enumerate(ranking_candidates)}

    for row in raw_rows:
        if row["body_part"] in rank_lookup:
            row["priority_rank"] = rank_lookup[row["body_part"]]

    # Ordered lagging areas and recommended canonical focus muscles
    ranked_rows = sorted(
        [r for r in raw_rows if r["priority_rank"] is not None],
        key=lambda r: r["priority_rank"],
    )
    lagging_areas = [
        r["body_part"]
        for r in ranked_rows
        if r["status"] in ("lagging", "above_ideal_trim")
    ]

    recommended_focus_muscles: list[str] = []
    source_rows_for_muscles = (
        [r for r in ranked_rows if r["status"] in ("lagging", "above_ideal_trim")]
        or ranked_rows[:3]
    )
    for r in source_rows_for_muscles[:4]:
        for m in r["target_muscles"]:
            if m not in recommended_focus_muscles:
                recommended_focus_muscles.append(m)

    # Bilateral bicep symmetry
    bicep_symmetry: dict[str, Any] = {
        "bicep_left_cm": round(bl, 2) if bl is not None else None,
        "bicep_right_cm": round(br, 2) if br is not None else None,
        "imbalance_cm": None,
        "dominant_side": None,
        "status": "unmeasured",
    }
    if bl is not None and br is not None:
        imbalance = round(abs(bl - br), 2)
        bicep_symmetry["imbalance_cm"] = imbalance
        bicep_symmetry["dominant_side"] = "left" if bl > br else ("right" if br > bl else "balanced")
        bicep_symmetry["status"] = "balanced" if imbalance <= 0.7 else "asymmetric"

    # Classical Sandow Triad: Neck ≈ Biceps ≈ Calves
    triad_vals = [v for v in (actuals["neck"], actuals["biceps"], actuals["calves"]) if v is not None]
    triad_spread_cm = round(max(triad_vals) - min(triad_vals), 2) if len(triad_vals) >= 2 else None

    # V-Taper ratio (chest / waist; ideal = 1 / 0.70 ≈ 1.43)
    v_taper_ratio = None
    if actuals["chest"] and actuals["waist"]:
        v_taper_ratio = round(actuals["chest"] / actuals["waist"], 2)

    harmony_score = round(sum(part_scores) / len(part_scores), 1) if part_scores else None
    bmi = round(w / ((h / 100.0) ** 2), 1) if (w and h) else None

    # Mannequin status map for SVG visualization
    mannequin_status: dict[str, str] = {}
    for row in raw_rows:
        if row["status"] == "unmeasured":
            continue
        state = "optimal"
        if row["status"] in ("lagging", "above_ideal_trim"):
            state = "priority"
        elif row["status"] == "dominant":
            state = "dominant"
        for m in row["target_muscles"]:
            if mannequin_status.get(m) != "priority":
                mannequin_status[m] = state

    return {
        "harmony_score": harmony_score,
        "measured_parts_count": len(part_scores),
        "anchor": {
            "wrist_cm": wrist,
            "height_cm": h,
            "frame_size": _classify_frame_size(h, wrist),
            "source": anchor_source,
            "ideal_chest_cm": round(ideal_chest, 2),
        },
        "v_taper_ratio": v_taper_ratio,
        "ideal_v_taper_ratio": 1.43,
        "classical_triad": {
            "neck_cm": actuals["neck"],
            "biceps_cm": actuals["biceps"],
            "calves_cm": actuals["calves"],
            "spread_cm": triad_spread_cm,
        },
        "bicep_symmetry": bicep_symmetry,
        "bmi_reference": bmi,
        "comparison_table": raw_rows,
        "lagging_areas": lagging_areas,
        "recommended_focus_muscles": recommended_focus_muscles,
        "priority_muscles": recommended_focus_muscles,  # Backwards-compatible alias
        "mannequin_status": mannequin_status,
        "disclaimer": SANDOW_DISCLAIMER,
    }
