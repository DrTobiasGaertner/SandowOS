"""Root Google ADK Orchestrator, Session Store factory, and Correlation-Aware Execution Service.

Coordinates the 4 specialized SandowOS ADK agents:
  - `intake_agent` (conversational interviewer & quarterly TrainingPlan generator)
  - `sandow_vision_agent` (multimodal physique proportion & symmetry coach)
  - `nutrition_agent` (multimodal meal macro estimator)
  - `analytics_agent` (short/mid/long-term longitudinal progress coach)

Features:
  - Configurable session store via `SESSION_BACKEND` (`memory` default using
    `InMemorySessionService`, or `sqlite` using ADK `DatabaseSessionService`).
  - Automatic `correlation_id` tracking across every ADK tool invocation via
    ADK `before_tool_callback` / `after_tool_callback`.
  - Safe base64 image decoding to `types.Part.from_bytes` without ever logging image data.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import uuid
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService, InMemorySessionService
from google.genai import types

from app.agents.analytics_agent import create_analytics_agent
from app.agents.intake_agent import create_intake_agent
from app.agents.nutrition_agent import create_nutrition_agent
from app.agents.sandow_vision_agent import create_sandow_vision_agent
from app.logging_utils import correlation_id_var, log_event, sanitize_value

logger = logging.getLogger("sandowos.adk")

APP_NAME = "sandow_os"

ORCHESTRATOR_INSTRUCTION = """You are SandowOS Orchestrator, the chief AI fitness coordinator.
Delegate user tasks cleanly to the appropriate specialist sub-agent:
- `intake_agent`: Stateful onboarding interview, body measurements, equipment profiling, and quarterly TrainingPlan creation.
- `sandow_vision_agent`: Physique proportion assessment combining optional check-in photos and Eugen Sandow Grecian Ideal ratios.
- `nutrition_agent`: Meal photo and/or text macro estimation.
- `analytics_agent`: Short-term (14d), mid-term (90d), and long-term longitudinal progress analysis and plateau detection.

Always keep guidance objective, respectful, and strictly non-medical.
"""

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def decode_base64_image(image_base64: str) -> bytes:
    """Decode raw or data-URI-prefixed base64 image bytes without logging content."""
    cleaned = image_base64.strip()
    if "," in cleaned and cleaned.lower().startswith("data:image/"):
        cleaned = cleaned.split(",", 1)[1]
    return base64.b64decode(cleaned, validate=True)


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from an agent reply (raw or ```json fenced)."""
    if not raw_text:
        return None
    stripped = raw_text.strip()

    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = _FENCED_JSON_RE.search(stripped)
    if match:
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(stripped[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def _before_tool_callback(tool: Any, args: dict[str, Any], tool_context: Any) -> None:
    """ADK callback logging tool invocations with propagated correlation_id."""
    cid = correlation_id_var.get() or (
        tool_context.state.get("correlation_id") if getattr(tool_context, "state", None) else ""
    )
    tool_name = getattr(tool, "name", None) or getattr(tool, "__name__", str(tool))
    if getattr(tool_context, "state", None) is not None and cid:
        tool_context.state["correlation_id"] = cid
    log_event(
        logger,
        level="INFO",
        action=f"adk.tool.start.{tool_name}",
        message=f"ADK tool '{tool_name}' invoked",
        correlation_id=cid or None,
        metadata={"tool": tool_name, "args_keys": sorted(list((args or {}).keys()))},
    )
    return None


def _after_tool_callback(
    tool: Any,
    args: dict[str, Any],
    tool_context: Any,
    tool_response: Any,
) -> None:
    """ADK callback logging tool completion with correlation_id and sanitized summary."""
    cid = correlation_id_var.get() or (
        tool_context.state.get("correlation_id") if getattr(tool_context, "state", None) else ""
    )
    tool_name = getattr(tool, "name", None) or getattr(tool, "__name__", str(tool))
    resp_summary = (
        {"keys": sorted(list(tool_response.keys()))}
        if isinstance(tool_response, dict)
        else {"type": type(tool_response).__name__}
    )
    log_event(
        logger,
        level="INFO",
        action=f"adk.tool.complete.{tool_name}",
        message=f"ADK tool '{tool_name}' completed",
        correlation_id=cid or None,
        metadata={"tool": tool_name, "response_summary": sanitize_value(resp_summary)},
    )
    return None


def build_session_service() -> BaseSessionService:
    """Construct the configured ADK SessionService (`memory` or `sqlite`)."""
    backend = os.getenv("SESSION_BACKEND", "memory").strip().lower()
    if backend == "sqlite":
        from google.adk.sessions import DatabaseSessionService

        db_url = os.getenv("SESSION_DB_URL", "sqlite:///./sandow_sessions.db")
        log_event(
            logger,
            level="INFO",
            action="adk.session_store.init",
            message="Initializing ADK DatabaseSessionService (SQLite)",
            metadata={"backend": "sqlite"},
        )
        return DatabaseSessionService(db_url=db_url)

    return InMemorySessionService()


def create_orchestrator_agent(model: str | None = None) -> LlmAgent:
    """Build the SandowOS root ADK LlmAgent wiring all four specialist sub-agents."""
    resolved_model = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
    return LlmAgent(
        name="sandow_orchestrator",
        model=resolved_model,
        description="Root SandowOS multi-agent coordinator routing across intake, vision, nutrition, and analytics.",
        instruction=ORCHESTRATOR_INSTRUCTION,
        sub_agents=[
            create_intake_agent(
                before_tool_callback=_before_tool_callback,
                after_tool_callback=_after_tool_callback,
            ),
            create_sandow_vision_agent(
                before_tool_callback=_before_tool_callback,
                after_tool_callback=_after_tool_callback,
            ),
            create_nutrition_agent(
                before_tool_callback=_before_tool_callback,
                after_tool_callback=_after_tool_callback,
            ),
            create_analytics_agent(
                before_tool_callback=_before_tool_callback,
                after_tool_callback=_after_tool_callback,
            ),
        ],
        before_tool_callback=_before_tool_callback,
        after_tool_callback=_after_tool_callback,
    )


class SandowAgentService:
    """Coordinates ADK sessions, stateful intake storage, and correlation-tracked agent execution."""

    def __init__(self, session_service: BaseSessionService | None = None) -> None:
        self.session_service = session_service or build_session_service()
        self.intake_agent = create_intake_agent(
            before_tool_callback=_before_tool_callback,
            after_tool_callback=_after_tool_callback,
        )
        self.vision_agent = create_sandow_vision_agent(
            before_tool_callback=_before_tool_callback,
            after_tool_callback=_after_tool_callback,
        )
        self.nutrition_agent = create_nutrition_agent(
            before_tool_callback=_before_tool_callback,
            after_tool_callback=_after_tool_callback,
        )
        self.analytics_agent = create_analytics_agent(
            before_tool_callback=_before_tool_callback,
            after_tool_callback=_after_tool_callback,
        )
        self.orchestrator_agent = create_orchestrator_agent()

        self._runners: dict[str, Runner] = {
            "intake_agent": self._make_runner(self.intake_agent),
            "sandow_vision_agent": self._make_runner(self.vision_agent),
            "nutrition_agent": self._make_runner(self.nutrition_agent),
            "analytics_agent": self._make_runner(self.analytics_agent),
            "sandow_orchestrator": self._make_runner(self.orchestrator_agent),
        }
        # In-process mirror for fast structured intake state access keyed by (user_hash, session_id)
        self._intake_states: dict[tuple[str, str], dict[str, Any]] = {}

    def _make_runner(self, agent: LlmAgent) -> Runner:
        return Runner(
            agent=agent,
            app_name=APP_NAME,
            session_service=self.session_service,
        )

    def get_intake_state(self, user_hash: str, session_id: str) -> dict[str, Any]:
        return dict(self._intake_states.get((user_hash, session_id), {}))

    def set_intake_state(self, user_hash: str, session_id: str, state: dict[str, Any]) -> None:
        self._intake_states[(user_hash, session_id)] = dict(state)

    async def run_agent(
        self,
        *,
        agent_key: str,
        user_hash: str,
        prompt_text: str,
        session_id: str | None = None,
        image_bytes: bytes | None = None,
        mime_type: str = "image/jpeg",
        session_state: dict[str, Any] | None = None,
    ) -> tuple[str, str, str]:
        """Execute an ADK Runner asynchronously with correlation_id propagated into session state."""
        runner = self._runners[agent_key]
        resolved_session_id = session_id or f"{agent_key}-{uuid.uuid4().hex[:12]}"
        cid = correlation_id_var.get()

        initial_state = dict(session_state or {})
        if cid:
            initial_state["correlation_id"] = cid

        existing = await self.session_service.get_session(
            app_name=APP_NAME,
            user_id=user_hash,
            session_id=resolved_session_id,
        )
        if existing is None:
            await self.session_service.create_session(
                app_name=APP_NAME,
                user_id=user_hash,
                session_id=resolved_session_id,
                state=initial_state,
            )
        elif getattr(existing, "state", None) is not None and cid:
            existing.state["correlation_id"] = cid

        parts: list[types.Part] = [types.Part(text=prompt_text)]
        if image_bytes is not None:
            parts.append(types.Part.from_bytes(data=image_bytes, mime_type=mime_type))

        message = types.Content(role="user", parts=parts)
        final_text = ""
        final_author = agent_key

        log_event(
            logger,
            level="INFO",
            action=f"adk.{agent_key}.invoke",
            message=f"Invoking ADK agent {agent_key}",
            metadata={
                "agent": agent_key,
                "has_image": image_bytes is not None,
                "image_bytes_len": len(image_bytes) if image_bytes else 0,
                "prompt_chars": len(prompt_text),
            },
        )

        async for event in runner.run_async(
            user_id=user_hash,
            session_id=resolved_session_id,
            new_message=message,
        ):
            if event.is_final_response() and event.content and event.content.parts:
                text_chunks = [p.text for p in event.content.parts if getattr(p, "text", None)]
                if text_chunks:
                    final_text = "\n".join(text_chunks).strip()
                    final_author = getattr(event, "author", None) or agent_key

        return resolved_session_id, final_author, final_text
