"""SandowOS FastAPI application wrapping Google ADK multi-agent backend for Cloud Run."""

from __future__ import annotations

import asyncio
import binascii
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.analytics_agent import get_analytics_gemini_model, summarize_analytics_inputs
from app.agents.intake_agent import (
    compute_missing_intake_fields,
    extract_measurements_from_state,
    get_fast_gemini_model,
    merge_intake_state,
)
from app.agents.orchestrator import SandowAgentService, decode_base64_image, extract_json_object
from app.auth import AuthenticatedUser, get_auth_mode, get_current_user
from app.logging_utils import (
    CorrelationIdMiddleware,
    build_sheet_log_entry,
    configure_logging,
    correlation_id_var,
    get_or_create_correlation_id,
    log_event,
    utc_now_iso,
)
from app.models import (
    AnalyticsActionItem,
    AnalyticsAssessRequest,
    AnalyticsAssessResponse,
    DetectedFoodItem,
    HorizonAssessment,
    IntakeChatRequest,
    IntakeChatResponse,
    LogsIngestRequest,
    LogsIngestResponse,
    NutritionEstimateRequest,
    NutritionEstimateResponse,
    SandowAssessmentRequest,
    SandowAssessmentResponse,
    SandowRatioRow,
    TrainingPlanExercise,
)
from app.tools.sandow_ratios import SANDOW_DISCLAIMER, compute_sandow_proportions
from app.tools.sheet_schemas import (
    CANONICAL_MUSCLE_GROUPS,
    ExerciseCategory,
    TabName,
    dict_to_row,
    export_schemas_dict,
)

configure_logging()
logger = logging.getLogger("sandowos.api")

_agent_service_singleton: SandowAgentService | None = None


def get_agent_service() -> SandowAgentService:
    """FastAPI dependency returning the shared SandowAgentService instance."""
    global _agent_service_singleton
    if _agent_service_singleton is None:
        _agent_service_singleton = SandowAgentService()
    return _agent_service_singleton


def get_request_timeout_seconds() -> float:
    try:
        return max(1.0, float(os.getenv("REQUEST_TIMEOUT_SECONDS", "60")))
    except ValueError:
        return 60.0


def _current_quarter_label(today: date | None = None) -> str:
    d = today or date.today()
    quarter = ((d.month - 1) // 3) + 1
    return f"{d.year}-Q{quarter}"


async def _run_with_timeout(coro: Any, *, action: str) -> Any:
    """Execute an async agent call with configurable timeout and clean 504 handling."""
    timeout = get_request_timeout_seconds()
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except asyncio.TimeoutError as exc:
        log_event(
            logger,
            level="ERROR",
            action=f"{action}.timeout",
            message=f"Operation timed out after {timeout}s",
            status="timeout",
            metadata={"timeout_seconds": timeout},
        )
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"AI request timed out after {timeout:.0f}s. Please retry.",
        ) from exc


def _parse_training_plan(raw_plan: Any) -> list[TrainingPlanExercise]:
    items: list[TrainingPlanExercise] = []
    if not isinstance(raw_plan, list):
        return items
    for raw_ex in raw_plan:
        if not isinstance(raw_ex, dict):
            continue
        try:
            cat_val = str(raw_ex.get("category", ExerciseCategory.COMPOUND.value)).strip().lower()
            if cat_val not in (ExerciseCategory.COMPOUND.value, ExerciseCategory.ISOLATION.value):
                cat_val = ExerciseCategory.COMPOUND.value
            items.append(
                TrainingPlanExercise(
                    day_name=str(raw_ex.get("day_name", "Day 1")),
                    exercise_name=str(raw_ex.get("exercise_name", "Compound Exercise")),
                    category=ExerciseCategory(cat_val),
                    target_muscles_csv=str(raw_ex.get("target_muscles_csv", "chest")),
                    sets=max(1, min(12, int(raw_ex.get("sets", 3)))),
                    reps_range=str(raw_ex.get("reps_range", "8-12")),
                    rest_seconds=max(15, min(600, int(raw_ex.get("rest_seconds", 90)))),
                    notes=str(raw_ex.get("notes", "")),
                )
            )
        except Exception:
            continue
    return items


def _mirror_logs_to_central_sheet(rows: list[dict[str, Any]]) -> bool:
    """Optionally append anonymized structured Logs rows into an admin central `_Logs` Google Sheet."""
    sheet_id = os.getenv("CENTRAL_LOGS_SHEET_ID", "").strip()
    if not sheet_id or not rows:
        return False

    tab_name = os.getenv("CENTRAL_LOGS_TAB_NAME", "_Logs").strip() or "_Logs"
    try:
        import google.auth
        from googleapiclient.discovery import build

        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
        service = build("sheets", "v4", credentials=creds, cache_discovery=False)
        values = [dict_to_row(TabName.LOGS, row) for row in rows]
        service.spreadsheets().values().append(
            spreadsheetId=sheet_id,
            range=f"{tab_name}!A1",
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": values},
        ).execute()
        return True
    except Exception as exc:
        log_event(
            logger,
            level="WARNING",
            action="logs.central_sheet_mirror",
            message=f"Could not mirror logs to central sheet: {type(exc).__name__}",
            status="error",
        )
        return False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    log_event(
        logger,
        level="INFO",
        action="app.startup",
        message="Starting SandowOS ADK FastAPI backend",
        metadata={
            "environment": os.getenv("ENVIRONMENT", "production"),
            "gemini_model": get_fast_gemini_model(),
            "gemini_analytics_model": get_analytics_gemini_model(),
            "session_backend": os.getenv("SESSION_BACKEND", "memory"),
        },
    )
    yield
    log_event(
        logger,
        level="INFO",
        action="app.shutdown",
        message="Shutting down SandowOS ADK FastAPI backend",
    )


app = FastAPI(
    title="SandowOS ADK Backend",
    version="1.0.0",
    description="Python 3.12 Google ADK multi-agent fitness API for SandowOS.",
    lifespan=lifespan,
)

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "https://script.google.com,https://script.googleusercontent.com",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Correlation-ID",
        "X-User-Id-Token",
        "X-App-Signature",
        "X-App-Timestamp",
        "X-User-Email",
        "X-User-Id",
    ],
    expose_headers=["X-Correlation-ID"],
)
app.add_middleware(CorrelationIdMiddleware)


# ---------------------------------------------------------------------------
# Exception Handlers (clean JSON responses + central traceback logging)
# ---------------------------------------------------------------------------


def _resolve_request_cid(request: Request) -> str:
    return (
        correlation_id_var.get()
        or getattr(request.state, "correlation_id", None)
        or get_or_create_correlation_id(request.headers.get("X-Correlation-ID"))
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    cid = _resolve_request_cid(request)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail,
            "code": f"http_{exc.status_code}",
            "correlation_id": cid,
        },
        headers={"X-Correlation-ID": cid},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    cid = _resolve_request_cid(request)
    # Strip raw `input` values so base64 images / sensitive fields never echo or log
    clean_errors = [
        {
            "loc": [str(part) for part in err.get("loc", [])],
            "msg": str(err.get("msg", "Invalid value")),
            "type": str(err.get("type", "validation_error")),
        }
        for err in exc.errors()
    ]
    log_event(
        logger,
        level="WARNING",
        action="http.validation_error",
        message=f"Validation failed on {request.method} {request.url.path}",
        correlation_id=cid,
        status="validation_error",
        metadata={"error_count": len(clean_errors), "fields": [e["loc"] for e in clean_errors]},
    )
    return JSONResponse(
        status_code=422,
        content={
            "error": "Request payload validation failed.",
            "code": "validation_error",
            "details": clean_errors,
            "correlation_id": cid,
        },
        headers={"X-Correlation-ID": cid},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    cid = _resolve_request_cid(request)
    log_event(
        logger,
        level="ERROR",
        action="http.unhandled_exception",
        message=f"Unhandled {type(exc).__name__} on {request.method} {request.url.path}",
        correlation_id=cid,
        status="error",
        metadata={"method": request.method, "path": request.url.path, "exception_type": type(exc).__name__},
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "An internal server error occurred.",
            "code": "internal_error",
            "correlation_id": cid,
        },
        headers={"X-Correlation-ID": cid},
    )


# ---------------------------------------------------------------------------
# Health & Schema Routes
# ---------------------------------------------------------------------------


@app.get("/health", tags=["ops"])
@app.get("/healthz", tags=["ops"], include_in_schema=False)
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "sandowos-adk",
        "models": {
            "fast_multimodal": get_fast_gemini_model(),
            "deep_analytics": get_analytics_gemini_model(),
        },
        "auth_mode": get_auth_mode().value,
        "session_backend": os.getenv("SESSION_BACKEND", "memory"),
        "timestamp": utc_now_iso(),
    }


@app.get("/v1/schemas", tags=["schema"])
@app.get("/api/v1/schemas", tags=["schema"], include_in_schema=False)
async def get_sheet_schemas() -> dict[str, Any]:
    """Return the canonical 7-tab Google Sheet schema contract."""
    return export_schemas_dict()


# ---------------------------------------------------------------------------
# 1. POST /v1/intake/chat — Stateful Conversational Intake Interviewer
# ---------------------------------------------------------------------------


@app.post("/v1/intake/chat", response_model=IntakeChatResponse, tags=["intake"])
async def intake_chat(
    payload: IntakeChatRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: SandowAgentService = Depends(get_agent_service),
) -> IntakeChatResponse:
    started = time.perf_counter()
    cid = correlation_id_var.get() or "none"
    session_id = payload.session_id or f"intake-{uuid.uuid4().hex[:12]}"

    prior_state = service.get_intake_state(user.user_hash, session_id)
    seeded_state = merge_intake_state(prior_state, payload.collected_state)
    missing_before = compute_missing_intake_fields(seeded_state)

    prompt = (
        "Continue the SandowOS quarterly intake interview.\n"
        f"current_collected_state: {json.dumps(seeded_state)}\n"
        f"currently_missing_fields: {json.dumps(missing_before)}\n"
        f"prior_sandow_assessment: {json.dumps(payload.sandow_assessment) if payload.sandow_assessment else 'null'}\n"
        f"user_message: {payload.message}"
    )

    session_id, _, raw_text = await _run_with_timeout(
        service.run_agent(
            agent_key="intake_agent",
            user_hash=user.user_hash,
            prompt_text=prompt,
            session_id=session_id,
            session_state={"intake_state": seeded_state},
        ),
        action="intake.chat",
    )

    parsed = extract_json_object(raw_text) or {}
    extracted_fields = parsed.get("extracted_fields") or parsed.get("collected_state") or {}
    merged_state = merge_intake_state(seeded_state, extracted_fields)
    service.set_intake_state(user.user_hash, session_id, merged_state)

    missing_after = compute_missing_intake_fields(merged_state)
    is_complete = len(missing_after) == 0

    sandow_report: dict[str, Any] | None = None
    training_plan: list[TrainingPlanExercise] | None = None
    plan_id: str | None = None
    quarter_label: str | None = None
    next_intake_due: str | None = None

    if is_complete:
        measurements = extract_measurements_from_state(merged_state)
        sandow_report = compute_sandow_proportions(**measurements)
        training_plan = _parse_training_plan(parsed.get("training_plan"))
        plan_id = str(uuid.uuid4())
        quarter_label = payload.quarter_label or _current_quarter_label()
        next_intake_due = (date.today() + timedelta(days=90)).isoformat()

    assistant_reply = str(
        parsed.get("assistant_reply")
        or raw_text
        or (
            "Your quarterly intake is complete and your Sandow-calibrated training plan is ready."
            if is_complete
            else f"Thanks! To complete your profile, please share: {', '.join(missing_after[:4])}."
        )
    )

    log_event(
        logger,
        action="intake.chat",
        message="Processed conversational intake turn",
        duration_ms=int((time.perf_counter() - started) * 1000),
        metadata={
            "session_id": session_id,
            "is_complete": is_complete,
            "missing_count": len(missing_after),
            "plan_exercises": len(training_plan) if training_plan else 0,
        },
    )

    return IntakeChatResponse(
        correlation_id=cid,
        session_id=session_id,
        assistant_reply=assistant_reply,
        collected_state=merged_state,
        missing_fields=missing_after,
        is_complete=is_complete,
        plan_id=plan_id,
        quarter_label=quarter_label,
        next_intake_due=next_intake_due,
        sandow_report=sandow_report,
        training_plan=training_plan,
    )


# ---------------------------------------------------------------------------
# 2. POST /v1/intake/sandow-assess — Deterministic Ratios + Multimodal Vision
# ---------------------------------------------------------------------------


@app.post("/v1/intake/sandow-assess", response_model=SandowAssessmentResponse, tags=["intake"])
async def sandow_assess(
    payload: SandowAssessmentRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: SandowAgentService = Depends(get_agent_service),
) -> SandowAssessmentResponse:
    started = time.perf_counter()
    cid = correlation_id_var.get() or "none"

    image_bytes: bytes | None = None
    if payload.image_base64:
        try:
            image_bytes = decode_base64_image(payload.image_base64)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid base64 image payload.",
            ) from exc

    measurements = payload.merged_measurements()
    ratios = compute_sandow_proportions(**measurements)

    visual_assessment_md: str | None = None
    symmetry_observations: list[str] = []
    posture_cues: list[str] = []
    lagging_areas = list(ratios["lagging_areas"])
    focus_muscles = list(ratios["recommended_focus_muscles"])
    confidence = 0.92 if image_bytes is None else 0.78
    disclaimer = SANDOW_DISCLAIMER

    if image_bytes is not None:
        prompt = (
            "Evaluate this user's physique check-in photo alongside their deterministic Eugen Sandow "
            "Grecian Ideal comparison table. Provide objective, respectful, non-judgmental proportion "
            "coaching, posture cues, and canonical focus muscle groups.\n"
            f"Goal: {payload.goal.value if payload.goal else 'unspecified'}\n"
            f"Pose note: {payload.pose_note or 'Standard check-in'}\n"
            f"Deterministic sandow_ratios output: {json.dumps(ratios)}"
        )
        _, _, raw_text = await _run_with_timeout(
            service.run_agent(
                agent_key="sandow_vision_agent",
                user_hash=user.user_hash,
                prompt_text=prompt,
                image_bytes=image_bytes,
                mime_type=payload.mime_type,
            ),
            action="intake.sandow_assess",
        )
        parsed = extract_json_object(raw_text) or {}
        visual_assessment_md = str(parsed.get("visual_assessment_md") or raw_text or "")
        symmetry_observations = [str(o) for o in (parsed.get("symmetry_observations") or [])]
        posture_cues = [str(c) for c in (parsed.get("posture_cues") or [])]

        for area in parsed.get("lagging_areas") or []:
            area_str = str(area).strip().lower()
            if area_str and area_str not in lagging_areas:
                lagging_areas.append(area_str)

        valid_muscles = set(CANONICAL_MUSCLE_GROUPS)
        for muscle in parsed.get("recommended_focus_muscles") or parsed.get("priority_muscles") or []:
            m_str = str(muscle).strip().lower()
            if m_str in valid_muscles and m_str not in focus_muscles:
                focus_muscles.append(m_str)

        try:
            confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.78))))
        except (TypeError, ValueError):
            confidence = 0.78
        if parsed.get("disclaimer"):
            disclaimer = str(parsed["disclaimer"])
    else:
        visual_assessment_md = (
            "Measurements-only Eugen Sandow Grecian Ideal assessment completed. "
            "Upload a check-in photo anytime for visual V-taper, symmetry, and posture cues."
        )

    log_event(
        logger,
        action="intake.sandow_assess",
        message="Completed Sandow proportion assessment",
        duration_ms=int((time.perf_counter() - started) * 1000),
        metadata={
            "has_photo": image_bytes is not None,
            "image_bytes_len": len(image_bytes) if image_bytes else 0,
            "harmony_score": ratios["harmony_score"],
            "lagging_count": len(lagging_areas),
        },
    )

    return SandowAssessmentResponse(
        correlation_id=cid,
        harmony_score=ratios["harmony_score"],
        anchor=ratios["anchor"],
        v_taper_ratio=ratios["v_taper_ratio"],
        bicep_symmetry=ratios["bicep_symmetry"],
        comparison_table=[SandowRatioRow(**row) for row in ratios["comparison_table"]],
        lagging_areas=lagging_areas,
        recommended_focus_muscles=focus_muscles,
        mannequin_status=ratios["mannequin_status"],
        visual_assessment_md=visual_assessment_md,
        symmetry_observations=symmetry_observations,
        posture_cues=posture_cues,
        confidence=confidence,
        disclaimer=disclaimer,
    )


# ---------------------------------------------------------------------------
# 3. POST /v1/nutrition/estimate — Multimodal Food & Macro Estimator
# ---------------------------------------------------------------------------


@app.post("/v1/nutrition/estimate", response_model=NutritionEstimateResponse, tags=["nutrition"])
async def nutrition_estimate(
    payload: NutritionEstimateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: SandowAgentService = Depends(get_agent_service),
) -> NutritionEstimateResponse:
    started = time.perf_counter()
    cid = correlation_id_var.get() or "none"

    image_bytes: bytes | None = None
    if payload.image_base64:
        try:
            image_bytes = decode_base64_image(payload.image_base64)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid base64 meal image payload.",
            ) from exc

    input_mode = "photo" if image_bytes is not None else "text"
    prompt = (
        f"Analyze this {payload.meal_type} meal and return strict JSON macros.\n"
        f"Input mode: {'photo + text' if (image_bytes and payload.text_description) else input_mode}\n"
        f"User goal: {payload.user_goal.value if payload.user_goal else 'unspecified'}\n"
        f"Text description: {payload.text_description or 'See attached meal photo.'}"
    )

    _, _, raw_text = await _run_with_timeout(
        service.run_agent(
            agent_key="nutrition_agent",
            user_hash=user.user_hash,
            prompt_text=prompt,
            image_bytes=image_bytes,
            mime_type=payload.mime_type,
        ),
        action="nutrition.estimate",
    )
    parsed = extract_json_object(raw_text) or {}

    raw_items = parsed.get("detected_items") or parsed.get("items") or []
    detected_items: list[DetectedFoodItem] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            continue
        try:
            detected_items.append(
                DetectedFoodItem(
                    name=str(raw_item.get("name", "Food item")),
                    portion=str(raw_item.get("portion", "1 serving")),
                    calories=max(0.0, float(raw_item.get("calories", 0.0))),
                    protein_g=max(0.0, float(raw_item.get("protein_g", 0.0))),
                    carbs_g=max(0.0, float(raw_item.get("carbs_g", 0.0))),
                    fat_g=max(0.0, float(raw_item.get("fat_g", 0.0))),
                    fiber_g=max(0.0, float(raw_item.get("fiber_g", 0.0))),
                )
            )
        except Exception:
            continue

    total_calories = float(
        parsed.get("total_calories", parsed.get("calories", sum(i.calories for i in detected_items)))
    )
    protein_g = float(parsed.get("protein_g", sum(i.protein_g for i in detected_items)))
    carbs_g = float(parsed.get("carbs_g", sum(i.carbs_g for i in detected_items)))
    fat_g = float(parsed.get("fat_g", sum(i.fat_g for i in detected_items)))
    fiber_g = float(parsed.get("fiber_g", sum(i.fiber_g for i in detected_items)))
    confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.72))))
    assumptions = [str(a) for a in (parsed.get("assumptions") or [])]
    if not assumptions and parsed.get("notes"):
        assumptions = [str(parsed["notes"])]

    description = str(parsed.get("description") or payload.text_description or "Logged meal")[:140]

    log_event(
        logger,
        action="nutrition.estimate",
        message="Estimated meal macros",
        duration_ms=int((time.perf_counter() - started) * 1000),
        metadata={
            "meal_type": payload.meal_type,
            "input_mode": input_mode,
            "has_photo": image_bytes is not None,
            "items_detected": len(detected_items),
            "total_calories": round(total_calories, 1),
            "confidence": confidence,
        },
    )

    return NutritionEstimateResponse(
        correlation_id=cid,
        meal_type=payload.meal_type,
        input_mode=input_mode,
        description=description,
        detected_items=detected_items,
        total_calories=round(max(0.0, total_calories), 1),
        protein_g=round(max(0.0, protein_g), 1),
        carbs_g=round(max(0.0, carbs_g), 1),
        fat_g=round(max(0.0, fat_g), 1),
        fiber_g=round(max(0.0, fiber_g), 1),
        confidence=confidence,
        assumptions=assumptions,
    )


# ---------------------------------------------------------------------------
# 4. POST /v1/analytics/assess — Multi-Horizon Progress Coach
# ---------------------------------------------------------------------------


def _parse_horizon(raw: Any, label: str, window_desc: str) -> HorizonAssessment:
    if isinstance(raw, dict):
        return HorizonAssessment(
            horizon_label=str(raw.get("horizon_label") or label),
            window_description=str(raw.get("window_description") or window_desc),
            status=str(raw.get("status") or "on_track"),
            summary_md=str(raw.get("summary_md") or "Assessment generated."),
            highlights=[str(h) for h in (raw.get("highlights") or [])],
        )
    return HorizonAssessment(
        horizon_label=label,
        window_description=window_desc,
        status="insufficient_data",
        summary_md="Log additional workouts, meals, and measurements to unlock deeper trend analysis.",
        highlights=[],
    )


@app.post("/v1/analytics/assess", response_model=AnalyticsAssessResponse, tags=["analytics"])
async def analytics_assess(
    payload: AnalyticsAssessRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    service: SandowAgentService = Depends(get_agent_service),
) -> AnalyticsAssessResponse:
    started = time.perf_counter()
    cid = correlation_id_var.get() or "none"
    snapshot_id = str(uuid.uuid4())
    generated_at = utc_now_iso()

    metrics = summarize_analytics_inputs(
        current_goal=payload.current_goal.value,
        lifts_summary=payload.lifts_summary,
        nutrition_summary=payload.nutrition_summary,
        measurements_history=payload.measurements_history,
        profile_context=payload.profile_context,
    )

    prompt = (
        "Produce Short-Term (2-4 weeks / last 14d), Mid-Term (1-3 months / last 90d), and "
        "Long-Term (3-12 months / overall trajectory) coaching assessments, key trends, plateau "
        "warnings, next-week adjustments, and 3 concrete action items strictly grounded in these metrics:\n"
        f"{json.dumps(metrics, indent=2)}"
    )

    _, _, raw_text = await _run_with_timeout(
        service.run_agent(
            agent_key="analytics_agent",
            user_hash=user.user_hash,
            prompt_text=prompt,
        ),
        action="analytics.assess",
    )
    parsed = extract_json_object(raw_text) or {}

    short_term = _parse_horizon(parsed.get("short_term"), "short_term", "Last 14 days (2-4 weeks)")
    mid_term = _parse_horizon(parsed.get("mid_term"), "mid_term", "Last 90 days (1-3 months)")
    long_term = _parse_horizon(parsed.get("long_term"), "long_term", "3-12 months overall trajectory")

    raw_actions = parsed.get("action_items") or []
    action_items: list[AnalyticsActionItem] = []
    for item in raw_actions:
        if not isinstance(item, dict):
            continue
        try:
            action_items.append(
                AnalyticsActionItem(
                    priority=str(item.get("priority", "medium")),
                    category=str(item.get("category", "training")),
                    title=str(item.get("title", "Focus adjustment")),
                    action=str(item.get("action", "")),
                    rationale=str(item.get("rationale", "")),
                )
            )
        except Exception:
            continue

    log_event(
        logger,
        action="analytics.assess",
        message="Generated multi-horizon progress assessment",
        duration_ms=int((time.perf_counter() - started) * 1000),
        metadata={
            "goal": payload.current_goal.value,
            "checkins": metrics["measurements"]["checkins_count"],
            "action_items": len(action_items),
        },
    )

    return AnalyticsAssessResponse(
        correlation_id=cid,
        snapshot_id=snapshot_id,
        generated_at=generated_at,
        current_goal=payload.current_goal,
        short_term=short_term,
        mid_term=mid_term,
        long_term=long_term,
        key_trends=[str(t) for t in (parsed.get("key_trends") or [])],
        plateau_warnings=[str(w) for w in (parsed.get("plateau_warnings") or [])],
        next_week_adjustments=[str(a) for a in (parsed.get("next_week_adjustments") or [])],
        action_items=action_items,
        metrics=metrics,
    )


# ---------------------------------------------------------------------------
# 5. POST /v1/logs/ingest — Central Batched Apps Script Log Ingestion
# ---------------------------------------------------------------------------


@app.post("/v1/logs/ingest", response_model=LogsIngestResponse, tags=["observability"])
async def ingest_logs(
    payload: LogsIngestRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> LogsIngestResponse:
    """Ingest batched Apps Script logs into Cloud Logging and optional central `_Logs` Sheet."""
    cid = correlation_id_var.get() or "none"
    sheet_rows: list[dict[str, Any]] = []

    for entry in payload.entries:
        entry_cid = entry.correlation_id or cid
        row_dict = log_event(
            logger,
            level=entry.level.value,
            component=entry.component.value,
            user_hash=user.user_hash,
            action=entry.action,
            correlation_id=entry_cid,
            duration_ms=entry.duration_ms,
            status=entry.status,
            message=entry.message,
            metadata=entry.metadata,
        )
        if entry.timestamp_iso:
            row_dict = build_sheet_log_entry(
                timestamp_iso=entry.timestamp_iso,
                level=row_dict["level"],
                component=row_dict["component"],
                user_hash=row_dict["user_hash"],
                action=row_dict["action"],
                correlation_id=row_dict["correlation_id"],
                duration_ms=row_dict["duration_ms"],
                status=row_dict["status"],
                message=row_dict["message"],
                metadata=entry.metadata,
            )
        sheet_rows.append(row_dict)

    mirrored = _mirror_logs_to_central_sheet(sheet_rows)
    return LogsIngestResponse(
        correlation_id=cid,
        accepted=len(sheet_rows),
        mirrored_to_central_sheet=mirrored,
    )
