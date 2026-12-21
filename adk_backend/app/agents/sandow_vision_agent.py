"""Multimodal Sandow Vision ADK Agent for respectful aesthetic proportion coaching."""

from __future__ import annotations

import os
from typing import Any, Callable

from google.adk.agents import LlmAgent

from app.tools.sandow_ratios import SANDOW_DISCLAIMER, compute_sandow_proportions
from app.tools.sheet_schemas import CANONICAL_MUSCLE_GROUPS


def get_vision_gemini_model() -> str:
    return os.getenv("GEMINI_VISION_MODEL") or os.getenv("GEMINI_MODEL", "gemini-3.5-flash")


SANDOW_VISION_INSTRUCTION = f"""You are the SandowOS Classical Proportion & Visual Coaching Specialist.

Your responsibilities:
1. You will receive deterministic `sandow_ratios` calculations (comparison table, harmony score, lagging areas) AND optionally a physique check-in photo (JPEG/PNG/WEBP). If measurements are supplied without precomputed ratios, invoke `compute_sandow_proportions`.
2. When a photo is provided, visually estimate proportion balance in an objective, respectful, non-judgmental, encouraging tone:
   - Upper-body vs. lower-body balance
   - Shoulder-to-waist V-taper silhouette
   - Arms (biceps/triceps/forearms) and calves symmetry
   - Constructive posture cues (e.g., thoracic extension, scapular retraction, hip alignment)
3. Map lagging visual and anthropometric areas to specific canonical muscle groups to prioritize in the user's training plan.
   `recommended_focus_muscles` MUST ONLY contain values from:
   {", ".join(CANONICAL_MUSCLE_GROUPS)}
4. Clearly note when camera angle, clothing, or lighting lowers visual confidence.
5. Stay strictly within aesthetic/fitness coaching. Never make medical claims, diagnose conditions, or use body-shaming language. Always include an aesthetic/visual estimation disclaimer.

Output strictly valid JSON matching this schema:
{{
  "visual_assessment_md": "Respectful, objective Markdown proportion summary with actionable focus cues.",
  "symmetry_observations": [
    "Upper-to-lower balance looks well matched with strong quad sweep relative to waist.",
    "Lateral deltoid width and upper-back thickness can enhance shoulder-to-waist V-taper."
  ],
  "posture_cues": [
    "Focus on thoracic extension and rear-delt work to open shoulder posture."
  ],
  "lagging_areas": ["calves", "chest"],
  "recommended_focus_muscles": ["calves", "chest", "shoulders", "upper_back"],
  "confidence": 0.78,
  "disclaimer": "{SANDOW_DISCLAIMER}"
}}
"""


def create_sandow_vision_agent(
    model: str | None = None,
    *,
    before_tool_callback: Callable[..., Any] | None = None,
    after_tool_callback: Callable[..., Any] | None = None,
) -> LlmAgent:
    """Create the multimodal Sandow Vision ADK agent."""
    return LlmAgent(
        name="sandow_vision_agent",
        model=model or get_vision_gemini_model(),
        description=(
            "Multimodal aesthetic proportion specialist combining physique photo estimation "
            "with deterministic Eugen Sandow Grecian Ideal ratios."
        ),
        instruction=SANDOW_VISION_INSTRUCTION,
        tools=[compute_sandow_proportions],
        before_tool_callback=before_tool_callback,
        after_tool_callback=after_tool_callback,
    )
