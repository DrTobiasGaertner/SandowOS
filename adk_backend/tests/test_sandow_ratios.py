"""Unit tests for Eugen Sandow Grecian Ideal proportion calculations."""

from __future__ import annotations

import pytest

from app.tools.sandow_ratios import (
    IDEAL_CHEST_MULTIPLIERS,
    SANDOW_DISCLAIMER,
    WRIST_TO_CHEST_MULTIPLIER,
    compute_sandow_proportions,
)


def _row_by_part(report: dict) -> dict[str, dict]:
    return {row["body_part"]: row for row in report["comparison_table"]}


def test_grecian_ideal_exact_wrist_formulas():
    wrist = 18.0
    ideal_chest = wrist * WRIST_TO_CHEST_MULTIPLIER  # 117.0 cm

    report = compute_sandow_proportions(
        height_cm=182.0,
        weight_kg=84.0,
        wrist_cm=wrist,
        chest_cm=ideal_chest,
        hips_cm=ideal_chest * 0.85,
        waist_cm=ideal_chest * 0.70,
        thigh_cm=ideal_chest * 0.53,
        neck_cm=ideal_chest * 0.37,
        bicep_left_cm=ideal_chest * 0.36,
        bicep_right_cm=ideal_chest * 0.36,
        calf_cm=ideal_chest * 0.34,
        forearm_cm=ideal_chest * 0.29,
    )

    assert report["anchor"]["source"] == "wrist_cm"
    assert report["anchor"]["wrist_cm"] == 18.0
    assert report["anchor"]["ideal_chest_cm"] == 117.0
    assert report["harmony_score"] == 100.0
    assert report["lagging_areas"] == []
    assert report["v_taper_ratio"] == pytest.approx(1.43, abs=0.01)
    assert report["disclaimer"] == SANDOW_DISCLAIMER

    rows = _row_by_part(report)
    assert set(rows.keys()) == set(IDEAL_CHEST_MULTIPLIERS.keys())
    for part, mult in IDEAL_CHEST_MULTIPLIERS.items():
        expected_ideal = round(ideal_chest * mult, 2)
        assert rows[part]["ideal_cm"] == expected_ideal
        assert rows[part]["diff_cm"] == 0.0
        assert rows[part]["pct_of_ideal"] == 100.0
        assert rows[part]["status"] == "on_target"
        assert rows[part]["priority_rank"] is not None


def test_lagging_priority_ranking_and_focus_muscles():
    # wrist = 17.5 -> ideal chest = 113.75, ideal waist = 79.62, ideal calves = 38.68, ideal biceps = 40.95
    report = compute_sandow_proportions(
        height_cm=180.0,
        weight_kg=82.0,
        wrist_cm=17.5,
        chest_cm=110.0,  # ~96.7% (on target)
        waist_cm=88.0,  # ~110.5% (+10.5% excess -> high trim priority)
        hips_cm=96.0,  # ~99.3%
        thigh_cm=60.0,  # ~99.5%
        neck_cm=42.0,  # ~99.8%
        bicep_left_cm=36.0,
        bicep_right_cm=37.5,  # avg 36.75 (~89.7% -> lagging)
        calf_cm=32.0,  # ~82.7% (largest deficit -> rank #1!)
        forearm_cm=33.0,  # ~100.0%
    )

    rows = _row_by_part(report)
    assert rows["calves"]["priority_rank"] == 1
    assert rows["calves"]["status"] == "lagging"
    assert rows["calves"]["diff_cm"] < 0

    assert rows["waist"]["status"] == "above_ideal_trim"
    assert rows["biceps"]["status"] == "lagging"

    # Lagging areas ordered by priority_rank
    assert report["lagging_areas"][0] == "calves"
    assert "waist" in report["lagging_areas"]
    assert "biceps" in report["lagging_areas"]
    assert "calves" in report["recommended_focus_muscles"]
    assert report["mannequin_status"]["calves"] == "priority"

    # Bilateral bicep asymmetry check (37.5 vs 36.0 -> 1.5 cm diff)
    assert report["bicep_symmetry"]["status"] == "asymmetric"
    assert report["bicep_symmetry"]["imbalance_cm"] == 1.5
    assert report["bicep_symmetry"]["dominant_side"] == "right"


def test_height_fallback_when_wrist_omitted():
    report = compute_sandow_proportions(
        height_cm=180.0,
        chest_cm=105.0,
        waist_cm=80.0,
    )

    assert report["anchor"]["source"] == "estimated_from_height_cm"
    assert report["anchor"]["wrist_cm"] == pytest.approx(18.81, abs=0.01)
    assert report["measured_parts_count"] == 2

    rows = _row_by_part(report)
    assert rows["chest"]["priority_rank"] is not None
    assert rows["waist"]["priority_rank"] is not None
    assert rows["calves"]["priority_rank"] is None
    assert rows["calves"]["status"] == "unmeasured"


def test_frame_size_classification():
    small_frame = compute_sandow_proportions(height_cm=185.0, wrist_cm=16.5)
    large_frame = compute_sandow_proportions(height_cm=175.0, wrist_cm=19.5)
    assert small_frame["anchor"]["frame_size"] == "small"
    assert large_frame["anchor"]["frame_size"] == "large"
