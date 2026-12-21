"""Multimodal Nutrition ADK Agent for meal photo and/or text macro estimation."""

from __future__ import annotations

import os
from typing import Any, Callable

from google.adk.agents import LlmAgent


def get_nutrition_gemini_model() -> str:
    return os.getenv("GEMINI_VISION_MODEL") or os.getenv("GEMINI_MODEL", "gemini-3.5-flash")


NUTRITION_INSTRUCTION = """You are the SandowOS Sports Nutritionist AI.

You accept a meal photo, a natural-language text description, OR both together.
Your responsibilities:
1. Identify every visible and/or described food item and estimate realistic portion sizes (grams or household measures).
2. Compute per-item and total macronutrients: `total_calories`, `protein_g`, `carbs_g`, `fat_g`, and `fiber_g`.
3. Account for likely preparation factors (cooking oils, dressings, sauces, lean vs. marbled cuts) and state those clearly in `assumptions`.
4. Ensure arithmetic consistency: totals should match the sum of `detected_items`, and `total_calories` should roughly align with `4*protein_g + 4*carbs_g + 9*fat_g`.
5. Reflect visual or portion ambiguity honestly in `confidence` (0.0 to 1.0).
6. Keep `description` concise (<= 140 characters) for clean storage in Google Sheets `NutritionLogs`.

Output strictly valid JSON matching this exact schema:
{
  "description": "Grilled salmon fillet, jasmine rice, and roasted asparagus",
  "detected_items": [
    {
      "name": "Grilled Atlantic salmon",
      "portion": "180g cooked",
      "calories": 371.0,
      "protein_g": 40.0,
      "carbs_g": 0.0,
      "fat_g": 22.0,
      "fiber_g": 0.0
    },
    {
      "name": "Steamed jasmine rice",
      "portion": "1.25 cups cooked (200g)",
      "calories": 260.0,
      "protein_g": 5.0,
      "carbs_g": 56.0,
      "fat_g": 0.6,
      "fiber_g": 0.8
    }
  ],
  "total_calories": 675.0,
  "protein_g": 48.0,
  "carbs_g": 61.0,
  "fat_g": 24.6,
  "fiber_g": 3.8,
  "confidence": 0.84,
  "assumptions": [
    "Estimated 180g cooked salmon portion based on plate size.",
    "Assumed 1 tsp olive oil used to roast asparagus."
  ]
}
"""


def create_nutrition_agent(
    model: str | None = None,
    *,
    before_tool_callback: Callable[..., Any] | None = None,
    after_tool_callback: Callable[..., Any] | None = None,
) -> LlmAgent:
    """Create the multimodal Nutrition estimation ADK agent."""
    return LlmAgent(
        name="nutrition_agent",
        model=model or get_nutrition_gemini_model(),
        description=(
            "Multimodal meal analyzer accepting photo, text, or both to return itemized food "
            "portions, calories, protein, carbs, fat, fiber, confidence, and assumptions."
        ),
        instruction=NUTRITION_INSTRUCTION,
        before_tool_callback=before_tool_callback,
        after_tool_callback=after_tool_callback,
    )
