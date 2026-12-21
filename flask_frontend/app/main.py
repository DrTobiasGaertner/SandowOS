"""SandowOS Flask Web App & Authenticated REST API Proxy for Cloud Run.

Replaces the Google Apps Script frontend with a stateless Python Flask app:
  - Google OAuth 2.0 SSO via Authlib (`openid`, `email`, `profile`, `drive.file`, `spreadsheets`)
  - Per-user private Google Drive/Sheets repository (`UserSheetRepo`)
  - Server-side authenticated calls to the SandowOS Python ADK backend (`AdkClient`)
    so `ADK_API_KEY` is never exposed to browser JavaScript.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    Response,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from app.adk_client import AdkClient, AdkClientError
from app.auth import (
    OAuthReauthRequired,
    clear_oauth_session,
    complete_google_oauth_callback,
    get_last_auth_failure,
    get_session_drive_cache,
    get_session_user,
    get_storage_mode,
    get_user_google_credentials,
    has_valid_session,
    init_oauth,
    is_local_storage_mode,
    login_required_api,
    login_required_page,
    oauth,
    persist_refreshed_credentials,
    resolve_oauth_redirect_uri,
    start_google_oauth_redirect,
    store_oauth_session,
    update_session_drive_cache,
)
from app.local_repo import LocalJsonRepo
from app.logger import (
    configure_logging,
    correlation_id_var,
    log_event,
    new_correlation_id,
    redact_string,
    user_hash_var,
    utc_now_iso,
)
from app.sheet_repo import UserSheetRepo

configure_logging()

BASE_DIR = Path(__file__).resolve().parent.parent
VALID_GOALS = ("lose_weight", "get_fit", "get_athletic", "gain_visual_muscle")
VALID_MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack", "pre_workout", "post_workout")
_DATA_URI_PREFIX_RE = re.compile(r"^data:image/[a-zA-Z0-9.+-]+;base64,", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _add_days_iso(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")


def _sanitize_macro_num(val: Any, fallback: float = 0.0) -> float:
    try:
        n = float(val)
        if n != n or n in (float("inf"), float("-inf")):
            return fallback
        return round(max(0.0, n), 1)
    except (TypeError, ValueError):
        return fallback


def _sanitize_meal_type(raw: Any) -> str:
    clean = str(raw or "lunch").strip().lower()
    return clean if clean in VALID_MEAL_TYPES else "lunch"


def _sanitize_detected_items(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "name": str(item.get("name") or "Food item").strip()[:120],
                "portion": str(item.get("portion") or "1 serving").strip()[:80],
                "calories": _sanitize_macro_num(item.get("calories"), 0.0),
                "protein_g": _sanitize_macro_num(item.get("protein_g"), 0.0),
                "carbs_g": _sanitize_macro_num(item.get("carbs_g"), 0.0),
                "fat_g": _sanitize_macro_num(item.get("fat_g"), 0.0),
                "fiber_g": _sanitize_macro_num(item.get("fiber_g"), 0.0),
            }
        )
    return out


def _summarize_nutrition_entries(entries: list[dict[str, Any]]) -> dict[str, float]:
    totals = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0}
    for row in entries or []:
        for k in totals:
            totals[k] += _sanitize_macro_num(row.get(k), 0.0)
    return {k: round(v, 1) for k, v in totals.items()}


def _summarize_nutrition_window(entries: list[dict[str, Any]], days_window: int) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_window)
    by_day: dict[str, dict[str, float]] = {}
    meals = 0
    for row in entries or []:
        ts_raw = str(row.get("timestamp_iso") or "").strip()
        try:
            dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if dt < cutoff:
            continue
        day = ts_raw[:10]
        bucket = by_day.setdefault(day, {"cal": 0.0, "pro": 0.0, "carb": 0.0, "fat": 0.0, "fib": 0.0})
        bucket["cal"] += _sanitize_macro_num(row.get("calories"))
        bucket["pro"] += _sanitize_macro_num(row.get("protein_g"))
        bucket["carb"] += _sanitize_macro_num(row.get("carbs_g"))
        bucket["fat"] += _sanitize_macro_num(row.get("fat_g"))
        bucket["fib"] += _sanitize_macro_num(row.get("fiber_g"))
        meals += 1

    days_logged = len(by_day)
    if days_logged == 0:
        return {
            "window_days": days_window,
            "days_logged": 0,
            "meals_count": 0,
            "avg_daily_calories": 0,
            "avg_daily_protein_g": 0.0,
            "avg_daily_carbs_g": 0.0,
            "avg_daily_fat_g": 0.0,
            "avg_daily_fiber_g": 0.0,
            "logging_consistency_pct": 0,
        }
    return {
        "window_days": days_window,
        "days_logged": days_logged,
        "meals_count": meals,
        "avg_daily_calories": round(sum(d["cal"] for d in by_day.values()) / days_logged),
        "avg_daily_protein_g": round(sum(d["pro"] for d in by_day.values()) / days_logged, 1),
        "avg_daily_carbs_g": round(sum(d["carb"] for d in by_day.values()) / days_logged, 1),
        "avg_daily_fat_g": round(sum(d["fat"] for d in by_day.values()) / days_logged, 1),
        "avg_daily_fiber_g": round(sum(d["fib"] for d in by_day.values()) / days_logged, 1),
        "logging_consistency_pct": min(100, round((days_logged / max(1, days_window)) * 100)),
    }


def _summarize_lifts_window(entries: list[dict[str, Any]], days_window: int) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_window)
    sessions: set[str] = set()
    sets_count = 0
    vol = 0.0
    rpe_vals: list[float] = []
    for row in entries or []:
        ts_raw = str(row.get("timestamp_iso") or "").strip()
        try:
            dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if dt < cutoff:
            continue
        sets_count += 1
        vol += _sanitize_macro_num(row.get("weight_kg")) * _sanitize_macro_num(row.get("reps"))
        sid = str(row.get("session_id") or "").strip() or ts_raw[:10]
        if sid:
            sessions.add(sid)
        try:
            rpe = float(row.get("rpe"))  # type: ignore[arg-type]
            if rpe > 0:
                rpe_vals.append(rpe)
        except (TypeError, ValueError):
            pass
    weeks = max(1.0, days_window / 7.0)
    return {
        "window_days": days_window,
        "sessions_count": len(sessions),
        "sets_count": sets_count,
        "total_volume_kg": round(vol),
        "avg_rpe": round(sum(rpe_vals) / len(rpe_vals), 2) if rpe_vals else None,
        "weekly_avg_sessions": round(len(sessions) / weeks, 1),
    }


def _sanitize_measurements_for_analytics(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows or []:
        sandow_obj: dict[str, Any] = {}
        raw_s = r.get("sandow_score_json")
        if isinstance(raw_s, str) and raw_s:
            try:
                parsed = json.loads(raw_s)
                if isinstance(parsed, dict):
                    sandow_obj = parsed
            except ValueError:
                pass
        elif isinstance(raw_s, dict):
            sandow_obj = raw_s

        def _opt_float(v: Any) -> float | None:
            if v in (None, ""):
                return None
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        out.append(
            {
                "date_iso": str(r.get("date_iso") or "")[:10],
                "weight_kg": _opt_float(r.get("weight_kg")),
                "neck_cm": _opt_float(r.get("neck_cm")),
                "chest_cm": _opt_float(r.get("chest_cm")),
                "waist_cm": _opt_float(r.get("waist_cm")),
                "hips_cm": _opt_float(r.get("hips_cm")),
                "bicep_cm": _opt_float(r.get("bicep_cm")),
                "forearm_cm": _opt_float(r.get("forearm_cm")),
                "thigh_cm": _opt_float(r.get("thigh_cm")),
                "calf_cm": _opt_float(r.get("calf_cm")),
                "sandow_harmony_score": _opt_float(sandow_obj.get("harmony_score")),
                "lagging_areas": sandow_obj.get("lagging_areas") if isinstance(sandow_obj.get("lagging_areas"), list) else [],
            }
        )
    return out


def _build_combined_analytics_md(adk_resp: dict[str, Any]) -> str:
    parts: list[str] = []
    for key, title in (
        ("short_term", "Short-Term (2–4 Weeks)"),
        ("mid_term", "Mid-Term (1–3 Months)"),
        ("long_term", "Long-Term (3–12 Months)"),
    ):
        section = adk_resp.get(key)
        if isinstance(section, dict) and section.get("summary_md"):
            parts.append(f"### {title}\n{section['summary_md']}")
    return "\n\n".join(parts) or "Multi-horizon AI progress assessment generated."


def _get_repo(*, force_refresh: bool = False) -> UserSheetRepo | LocalJsonRepo:
    factory = current_app.config.get("SHEET_REPO_FACTORY")
    if callable(factory):
        return factory()
    if is_local_storage_mode():
        user = get_session_user()
        if not user:
            raise OAuthReauthRequired("Google SSO session required. Please sign in.")
        data_dir = current_app.config.get("LOCAL_DATA_DIR") or os.getenv("LOCAL_DATA_DIR") or "/tmp/sandowos_data"
        repo: UserSheetRepo | LocalJsonRepo = LocalJsonRepo(
            user_hash=user["user_hash"],
            data_dir=data_dir,
        )
        g._sheet_repo = repo
        return repo
    creds = get_user_google_credentials(force_refresh=force_refresh, raise_on_auth_error=True)
    if creds is None:
        raise OAuthReauthRequired("Google OAuth session expired or invalid. Please sign in again.")
    cache = get_session_drive_cache()
    repo = UserSheetRepo(
        credentials=creds,
        cache=cache,
        on_token_refreshed=persist_refreshed_credentials,
    )
    g._sheet_repo = repo
    return repo


def _sync_repo_cache() -> None:
    repo = getattr(g, "_sheet_repo", None)
    if repo is not None and isinstance(repo.cache, dict) and repo.cache:
        update_session_drive_cache(repo.cache)


def _get_adk() -> AdkClient:
    factory = current_app.config.get("ADK_CLIENT_FACTORY")
    if callable(factory):
        return factory()
    return AdkClient()


def _api_error(message: str, status_code: int = 400, *, cid: str | None = None) -> tuple[Response, int]:
    resolved_cid = cid or correlation_id_var.get() or new_correlation_id()
    return (
        jsonify(
            {
                "error": redact_string(message),
                "correlation_id": resolved_cid,
            }
        ),
        status_code,
    )


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )

    env = os.getenv("ENVIRONMENT", "production").strip().lower()
    secret_key = os.getenv("FLASK_SECRET_KEY", "").strip()
    if not secret_key:
        if env == "local":
            secret_key = "sandowos-local-dev-secret-change-in-prod"
        else:
            secret_key = os.urandom(32).hex()

    app.config.update(
        SECRET_KEY=secret_key,
        GOOGLE_CLIENT_ID=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
        GOOGLE_CLIENT_SECRET=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
        STORAGE_MODE=os.getenv("STORAGE_MODE", "sheets").strip().lower(),
        LOCAL_DATA_DIR=os.getenv("LOCAL_DATA_DIR", "/tmp/sandowos_data").strip(),
        SESSION_COOKIE_NAME="sandowos_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=(env != "local"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,  # 8 MB max upload ceiling
    )
    if test_config:
        app.config.update(test_config)

    # Cloud Run & Cloud Shell Web Preview terminate TLS and forward X-Forwarded-Proto/Host
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)  # type: ignore[method-assign]

    init_oauth(app)

    # ------------------------ Request Lifecycle Middleware ------------------------

    @app.before_request
    def _before_request() -> None:
        cid = new_correlation_id(request.headers.get("X-Correlation-ID"))
        g._cid_token = correlation_id_var.set(cid)
        g._started = time.perf_counter()
        user = get_session_user()
        g._user_token = user_hash_var.set(user["user_hash"] if user else "anonymous")

    @app.after_request
    def _after_request(response: Response) -> Response:
        _sync_repo_cache()
        cid = correlation_id_var.get() or "none"
        response.headers["X-Correlation-ID"] = cid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.teardown_request
    def _teardown_request(_exc: BaseException | None) -> None:
        cid_tok = g.pop("_cid_token", None)
        if cid_tok is not None:
            correlation_id_var.reset(cid_tok)
        user_tok = g.pop("_user_token", None)
        if user_tok is not None:
            user_hash_var.reset(user_tok)

    @app.errorhandler(AdkClientError)
    def _handle_adk_error(exc: AdkClientError) -> tuple[Response, int]:
        return _api_error(str(exc), exc.status_code, cid=exc.correlation_id or correlation_id_var.get())

    @app.errorhandler(HttpError)
    def _handle_google_api_error(exc: HttpError) -> tuple[Response, int]:
        cid = correlation_id_var.get() or new_correlation_id()
        status_code = getattr(getattr(exc, "resp", None), "status", 502) or 502
        reason = getattr(exc, "_get_reason", lambda: str(exc))()
        log_event(
            level="WARNING" if status_code == 401 else "ERROR",
            action="google_api.http_error",
            message=f"Google Drive/Sheets API error ({status_code}): {reason}",
            status="unauthorized" if status_code == 401 else "error",
            correlation_id=cid,
            metadata={"status_code": status_code, "path": request.path},
            exc_info=(status_code >= 500),
        )
        if status_code == 401:
            clear_oauth_session()
            return (
                jsonify(
                    {
                        "error": "Your Google Drive/Sheets session is invalid or expired. Please sign in again.",
                        "code": "unauthorized",
                        "login_url": url_for("login_page"),
                        "correlation_id": cid,
                    }
                ),
                401,
            )
        return _api_error(f"Google Drive/Sheets error ({status_code}): {reason}", 502, cid=cid)

    @app.errorhandler(OAuthReauthRequired)
    @app.errorhandler(RefreshError)
    @app.errorhandler(PermissionError)
    def _handle_reauth_error(exc: Exception) -> tuple[Response, int] | Response:
        cid = correlation_id_var.get() or new_correlation_id()
        log_event(
            level="WARNING",
            action="auth.reauth_required",
            message=f"Re-authentication required ({type(exc).__name__}): {exc}",
            status="unauthorized",
            correlation_id=cid,
            metadata={"path": request.path, "exception_type": type(exc).__name__},
        )
        clear_oauth_session()
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "error": redact_string(str(exc)) or "Session expired. Please sign in again.",
                        "code": "unauthorized",
                        "login_url": url_for("login_page"),
                        "correlation_id": cid,
                    }
                ),
                401,
            )
        return redirect(url_for("login_page", error="Your Google session expired. Please sign in again."))

    @app.errorhandler(Exception)
    def _handle_unexpected_error(exc: Exception) -> tuple[Response, int] | Response:
        if isinstance(exc, HTTPException):
            return exc
        cid = correlation_id_var.get() or new_correlation_id()
        log_event(
            level="ERROR",
            action="http.unhandled_exception",
            message=f"Unhandled {type(exc).__name__} on {request.method} {request.path}: {exc}",
            status="error",
            correlation_id=cid,
            metadata={"path": request.path, "method": request.method, "type": type(exc).__name__},
            exc_info=True,
        )
        if request.path.startswith("/api/"):
            return _api_error("An internal server error occurred. Please retry.", 500, cid=cid)
        return (
            render_template(
                "login.html",
                error=f"Something went wrong (ref: {cid}). Please sign in again.",
                oauth_configured=bool(app.config.get("GOOGLE_CLIENT_ID")),
            ),
            500,
        )

    # ------------------------ Health, Favicon & Auth Routes ------------------------

    @app.get("/favicon.ico")
    def favicon() -> tuple[str, int]:
        return "", 204

    @app.get("/health")
    @app.get("/healthz")
    def health() -> Response:
        return jsonify(
            {
                "status": "ok",
                "service": "sandowos-flask-frontend",
                "timestamp": utc_now_iso(),
            }
        )

    @app.get("/")
    @login_required_page
    def index_page() -> str:
        return render_template("index.html", user=get_session_user())

    @app.get("/login")
    def login_page() -> Any:
        if has_valid_session():
            return redirect(url_for("index_page"))
        return render_template(
            "login.html",
            error=request.args.get("error", ""),
            oauth_configured=bool(app.config.get("GOOGLE_CLIENT_ID") and app.config.get("GOOGLE_CLIENT_SECRET")),
        )

    @app.get("/login/google")
    def login_google() -> Any:
        if not app.config.get("GOOGLE_CLIENT_ID") or not app.config.get("GOOGLE_CLIENT_SECRET"):
            return redirect(
                url_for(
                    "login_page",
                    error="GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not configured on the server.",
                )
            )
        next_path = request.args.get("next", "/")
        if not next_path.startswith("/") or next_path.startswith("//"):
            next_path = "/"
        session["oauth_next"] = next_path
        return start_google_oauth_redirect()

    @app.get("/auth/callback")
    def auth_callback() -> Any:
        cid = correlation_id_var.get() or new_correlation_id()
        try:
            token = complete_google_oauth_callback()
            has_access_token = bool(str(token.get("access_token") or "").strip())
            has_refresh_token = bool(str(token.get("refresh_token") or "").strip())
            log_event(
                level="INFO",
                action="auth.callback_tokens",
                message=(
                    f"Google OAuth callback received token response "
                    f"(has_access_token={has_access_token}, has_refresh_token={has_refresh_token})"
                ),
                status="ok",
                correlation_id=cid,
                metadata={
                    "has_access_token": has_access_token,
                    "has_refresh_token": has_refresh_token,
                    "pid": os.getpid(),
                },
            )
            userinfo = token.get("userinfo")
            if not userinfo:
                userinfo = oauth.google.userinfo(token=token)
            user = store_oauth_session(token, dict(userinfo))
            log_event(
                level="INFO",
                action="auth.login",
                message=(
                    f"Completed Google OAuth sign-in "
                    f"(has_access_token={has_access_token}, has_refresh_token={has_refresh_token})"
                ),
                status="ok",
                correlation_id=cid,
                user_hash=user["user_hash"],
                metadata={
                    "has_access_token": has_access_token,
                    "has_refresh_token": has_refresh_token,
                    "pid": os.getpid(),
                },
            )
            next_path = session.pop("oauth_next", "/")
            if not isinstance(next_path, str) or not next_path.startswith("/") or next_path.startswith("//"):
                next_path = "/"
            return redirect(next_path)
        except Exception as e:
            resolved_redirect = resolve_oauth_redirect_uri()
            state_param = request.args.get("state") or ""
            has_state_cookie = bool(state_param and f"_state_google_{state_param}" in session)
            logging.exception(
                "Google OAuth callback failed (cid=%s, redirect_uri=%s, has_state_cookie=%s, "
                "scheme=%s, host=%s): %s: %s",
                cid,
                resolved_redirect,
                has_state_cookie,
                request.scheme,
                request.host,
                type(e).__name__,
                e,
            )
            print(
                redact_string(
                    f"[auth_callback ERROR cid={cid}] {type(e).__name__}: {e}\n{traceback.format_exc()}"
                ),
                file=sys.stderr,
                flush=True,
            )
            log_event(
                level="ERROR",
                action="auth.callback_error",
                message=f"Google OAuth callback failed: {type(e).__name__}: {e}",
                status="unauthorized",
                correlation_id=cid,
                metadata={
                    "exception_type": type(e).__name__,
                    "redirect_uri": resolved_redirect,
                    "has_state_cookie": has_state_cookie,
                    "request_scheme": request.scheme,
                    "request_host": request.host,
                },
                exc_info=True,
            )
            clear_oauth_session()
            return redirect(url_for("login_page", error="Google Sign-In failed. Please try again."))

    @app.route("/logout", methods=["POST", "GET"])
    def logout() -> Any:
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        clear_oauth_session()
        log_event(
            level="INFO",
            action="auth.logout",
            message="User signed out",
            status="ok",
            correlation_id=cid,
            user_hash=user["user_hash"] if user else "anonymous",
        )
        if request.is_json or "application/json" in (request.headers.get("Accept") or ""):
            resp: Response = jsonify({"ok": True, "login_url": url_for("login_page")})
        else:
            resp = redirect(url_for("login_page"))
        resp.delete_cookie(
            app.config["SESSION_COOKIE_NAME"],
            path="/",
            httponly=True,
            samesite=app.config["SESSION_COOKIE_SAMESITE"],
            secure=app.config["SESSION_COOKIE_SECURE"],
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ------------------------ Authenticated API Routes ------------------------

    @app.get("/api/bootstrap")
    @login_required_api
    def api_bootstrap() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        assert user is not None
        try:
            repo = _get_repo()
        except (OAuthReauthRequired, RefreshError, PermissionError) as exc:
            auth_reason, auth_details = get_last_auth_failure()
            log_event(
                level="WARNING",
                action="bootstrap.unauthorized",
                message=(
                    f"api_bootstrap returning 401 before Drive call: "
                    f"reason={auth_reason or type(exc).__name__} ({exc})"
                ),
                status="unauthorized",
                correlation_id=cid,
                metadata={
                    "path": request.path,
                    "stage": "get_repo",
                    "reason": auth_reason or type(exc).__name__,
                    "pid": os.getpid(),
                    **auth_details,
                },
            )
            raise
        adk = _get_adk()

        try:
            repo_info = repo.get_or_create_user_spreadsheet()
        except HttpError as exc:
            if getattr(getattr(exc, "resp", None), "status", None) == 401:
                drive_reason = redact_string(getattr(exc, "_get_reason", lambda: str(exc))())
                # Attempt a single forced OAuth token refresh and retry before requiring re-login
                refreshed = get_user_google_credentials(force_refresh=True)
                if refreshed is not None:
                    repo.reset_clients(refreshed)
                    try:
                        repo_info = repo.get_or_create_user_spreadsheet()
                    except HttpError as retry_exc:
                        if getattr(getattr(retry_exc, "resp", None), "status", None) == 401:
                            retry_reason = redact_string(getattr(retry_exc, "_get_reason", lambda: str(retry_exc))())
                            log_event(
                                level="WARNING",
                                action="bootstrap.unauthorized",
                                message=(
                                    f"api_bootstrap returning 401 after forced token refresh retry: "
                                    f"drive_reason={retry_reason}"
                                ),
                                status="unauthorized",
                                correlation_id=cid,
                                metadata={
                                    "path": request.path,
                                    "stage": "drive_retry_after_refresh",
                                    "reason": "drive_401_after_refresh",
                                    "drive_reason": retry_reason,
                                    "pid": os.getpid(),
                                },
                            )
                        raise
                else:
                    refresh_reason, refresh_details = get_last_auth_failure()
                    resolved_reason = refresh_reason or "force_refresh_returned_none"
                    log_event(
                        level="WARNING",
                        action="bootstrap.unauthorized",
                        message=(
                            f"api_bootstrap returning 401: Drive/Sheets returned 401 ({drive_reason}) "
                            f"and forced token refresh failed (reason={resolved_reason})"
                        ),
                        status="unauthorized",
                        correlation_id=cid,
                        metadata={
                            "path": request.path,
                            "stage": "drive_401_refresh_failed",
                            "reason": resolved_reason,
                            "drive_reason": drive_reason,
                            "pid": os.getpid(),
                            **refresh_details,
                        },
                    )
                    raise
            else:
                raise
        profile = repo.get_profile()
        if not profile:
            profile = repo.upsert_profile(
                {
                    "user_id": user["user_id"],
                    "email": user["email"],
                    "updated_at": utc_now_iso(),
                    "last_intake_date": "",
                    "next_intake_due": "",
                    "goal": "gain_visual_muscle",
                    "hours_per_week": 4,
                    "equipment": "full_gym",
                    "isolation_machines_json": "[]",
                    "compound_lifts_json": "[]",
                    "sandow_report_json": "{}",
                }
            )

        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        next_due = str(profile.get("next_intake_due") or "")[:10]
        quarterly_due = bool(next_due and next_due <= today_iso)
        needs_initial_intake = not str(profile.get("last_intake_date") or "").strip()

        thirty_days_ago = _add_days_iso(-30)
        tomorrow_iso = _add_days_iso(1)

        lift_logs = repo.get_lifts_last_n_days(30)
        rolling_10d = repo.get_rolling_muscle_volume(10)
        nutrition_logs = repo.get_nutrition_range(thirty_days_ago, tomorrow_iso)
        training_plan = repo.get_training_plan()
        body_measurements = repo.get_body_measurements(60)
        analytics_snapshots = repo.get_analytics_snapshots(50)
        adk_health = adk.check_health(cid)

        storage_mode = get_storage_mode()
        log_event(
            level="INFO",
            action="app.bootstrap",
            message=(
                (
                    "Initialized local SandowOS data store on first login"
                    if storage_mode == "local"
                    else "Provisioned SandowOS_DB in SandowOS Fitness Data on first login"
                )
                if repo_info["created"]
                else f"Bootstrapped SandowOS Flask session (storage_mode={storage_mode})"
            ),
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={
                "storage_mode": storage_mode,
                "sheet_created": repo_info["created"],
                "plan_exercises": len(training_plan),
                "lift_logs_30d": len(lift_logs),
                "nutrition_logs_30d": len(nutrition_logs),
                "adk_online": adk_health["ok"],
            },
            sheet_repo=repo,
            write_sheet=True,
        )

        return jsonify(
            {
                "authorized": True,
                "storage_mode": storage_mode,
                "correlation_id": cid,
                "first_login_sheet_created": repo_info["created"],
                "spreadsheet_url": repo_info["spreadsheet_url"],
                "spreadsheet_name": repo_info["spreadsheet_name"],
                "folder_url": repo_info["folder_url"],
                "user": user,
                "next_intake_due": next_due,
                "intake_reminder": {
                    "quarterly_due": quarterly_due,
                    "needs_initial_intake": needs_initial_intake,
                    "next_intake_due": next_due,
                    "last_intake_date": str(profile.get("last_intake_date") or "")[:10],
                },
                "connection_status": {
                    "sheet_ok": True,
                    "storage_mode": storage_mode,
                    "adk_ok": adk_health["ok"],
                    "adk_latency_ms": adk_health.get("latency_ms"),
                    "checked_at": utc_now_iso(),
                },
                "profile": profile,
                "training_plan": training_plan,
                "lift_logs": lift_logs,
                "rolling_10d_muscles": rolling_10d,
                "nutrition_logs": nutrition_logs,
                "body_measurements": body_measurements,
                "analytics_snapshots": analytics_snapshots,
            }
        )

    @app.get("/api/connection-status")
    @login_required_api
    def api_connection_status() -> Response:
        cid = correlation_id_var.get() or new_correlation_id()
        storage_mode = get_storage_mode()
        sheet_ok = False
        try:
            _get_repo().get_or_create_user_spreadsheet()
            sheet_ok = True
        except Exception:
            sheet_ok = False
        adk_health = _get_adk().check_health(cid)
        return jsonify(
            {
                "correlation_id": cid,
                "storage_mode": storage_mode,
                "sheet_ok": sheet_ok,
                "adk_ok": adk_health["ok"],
                "adk_latency_ms": adk_health.get("latency_ms"),
                "checked_at": utc_now_iso(),
            }
        )

    # ------------------------ Intake & Plan Routes ------------------------

    @app.post("/api/intake/chat")
    @login_required_api
    def api_intake_chat() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        assert user is not None
        body = request.get_json(silent=True) or {}
        message = str(body.get("message") or "").strip()
        if not message:
            return _api_error("message is required.", 400, cid=cid)

        adk_resp = _get_adk().intake_chat(
            {
                "session_id": body.get("session_id") or None,
                "message": message,
                "collected_state": body.get("collected_state") or {},
                "sandow_assessment": body.get("sandow_assessment") or None,
                "quarter_label": body.get("quarter_label") or None,
            },
            user_email=user["email"],
            user_id=user["user_id"],
            correlation_id=cid,
        )

        log_event(
            level="INFO",
            action="intake.chat",
            message=(
                "Completed conversational intake interview (draft plan ready)"
                if adk_resp.get("is_complete")
                else "Processed intake chat turn"
            ),
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={
                "is_complete": bool(adk_resp.get("is_complete")),
                "missing_count": len(adk_resp.get("missing_fields") or []),
                "plan_exercises": len(adk_resp.get("training_plan") or []),
            },
        )
        return jsonify(adk_resp)

    @app.post("/api/intake/sandow-assess")
    @login_required_api
    def api_intake_sandow_assess() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        assert user is not None
        body = request.get_json(silent=True) or {}
        repo = _get_repo()

        raw_image = _DATA_URI_PREFIX_RE.sub("", str(body.get("image_base64") or "").strip())
        mime_candidate = str(body.get("mime_type") or "image/jpeg").strip().lower()
        safe_mime = mime_candidate if mime_candidate in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"

        measurements_raw = body.get("measurements") or {}
        clean_measurements: dict[str, float] = {}
        if isinstance(measurements_raw, dict):
            for k, v in measurements_raw.items():
                if v not in (None, ""):
                    try:
                        clean_measurements[k] = float(v)
                    except (TypeError, ValueError):
                        pass

        if not raw_image and not clean_measurements:
            return _api_error("Provide at least one measurement or a physique photo.", 400, cid=cid)

        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        file_id = ""
        if raw_image:
            file_id = repo.save_photo_to_drive(
                raw_image,
                mime_type=safe_mime,
                filename=f"sandow-intake-{today_iso}.jpg",
                category="intake",
            )

        raw_goal = str(body.get("goal") or "").strip().lower()
        safe_goal = raw_goal if raw_goal in VALID_GOALS else None

        vision_resp = _get_adk().assess_sandow(
            {
                "image_base64": raw_image or None,
                "mime_type": safe_mime,
                "goal": safe_goal,
                "height_cm": clean_measurements.get("height_cm"),
                "weight_kg": clean_measurements.get("weight_kg"),
                "wrist_cm": clean_measurements.get("wrist_cm"),
                "measurements": clean_measurements or None,
                "pose_note": body.get("pose_note") or None,
            },
            user_email=user["email"],
            user_id=user["user_id"],
            correlation_id=cid,
        )

        report_to_store = {
            "harmony_score": vision_resp.get("harmony_score"),
            "anchor": vision_resp.get("anchor"),
            "v_taper_ratio": vision_resp.get("v_taper_ratio"),
            "bicep_symmetry": vision_resp.get("bicep_symmetry"),
            "comparison_table": vision_resp.get("comparison_table") or [],
            "lagging_areas": vision_resp.get("lagging_areas") or [],
            "recommended_focus_muscles": vision_resp.get("recommended_focus_muscles") or [],
            "mannequin_status": vision_resp.get("mannequin_status") or {},
            "visual_assessment_md": vision_resp.get("visual_assessment_md") or "",
            "symmetry_observations": vision_resp.get("symmetry_observations") or [],
            "posture_cues": vision_resp.get("posture_cues") or [],
            "confidence": vision_resp.get("confidence"),
            "disclaimer": vision_resp.get("disclaimer") or "",
            "photo_drive_file_id": file_id or None,
            "assessed_at": utc_now_iso(),
        }

        saved = repo.save_sandow_assessment(user, clean_measurements, file_id, report_to_store)

        log_event(
            level="INFO",
            action="intake.sandow_assess",
            message="Completed Sandow proportion assessment and saved to Profile & BodyMeasurements",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={
                "has_photo": bool(file_id),
                "photo_drive_file_id": file_id or None,
                "harmony_score": vision_resp.get("harmony_score"),
            },
            sheet_repo=repo,
            write_sheet=True,
        )

        return jsonify(
            {
                **vision_resp,
                "photo_drive_file_id": file_id,
                "profile": saved["profile"],
                "measurement_entry": saved["measurement_entry"],
                "sandow_report": report_to_store,
            }
        )

    @app.post("/api/plan/save")
    @login_required_api
    def api_plan_save() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        assert user is not None
        body = request.get_json(silent=True) or {}
        repo = _get_repo()

        training_plan = body.get("training_plan") or []
        if not isinstance(training_plan, list) or len(training_plan) == 0:
            return _api_error("Cannot save an empty training plan.", 400, cid=cid)

        s = body.get("collected_state") or {}
        now_iso = utc_now_iso()
        today_iso = now_iso[:10]
        next_due_iso = _add_days_iso(90)
        quarter_num = ((datetime.now(timezone.utc).month - 1) // 3) + 1
        quarter_label = str(body.get("quarter_label") or f"{today_iso[:4]}-Q{quarter_num}")

        raw_goal = str(s.get("goal") or "gain_visual_muscle").strip().lower()
        safe_goal = raw_goal if raw_goal in VALID_GOALS else "gain_visual_muscle"

        profile_row = repo.upsert_profile(
            {
                "user_id": user["user_id"],
                "email": user["email"],
                "updated_at": now_iso,
                "last_intake_date": today_iso,
                "next_intake_due": next_due_iso,
                "goal": safe_goal,
                "height_cm": s.get("height_cm", ""),
                "weight_kg": s.get("weight_kg", ""),
                "neck_cm": s.get("neck_cm", ""),
                "chest_cm": s.get("chest_cm", ""),
                "waist_cm": s.get("waist_cm", ""),
                "hips_cm": s.get("hips_cm", ""),
                "bicep_left_cm": s.get("bicep_left_cm", ""),
                "bicep_right_cm": s.get("bicep_right_cm", ""),
                "forearm_cm": s.get("forearm_cm", ""),
                "thigh_cm": s.get("thigh_cm", ""),
                "calf_cm": s.get("calf_cm", ""),
                "wrist_cm": s.get("wrist_cm", ""),
                "hours_per_week": s.get("hours_per_week", ""),
                "equipment": s.get("equipment") or "full_gym",
                "isolation_machines_json": json.dumps(s.get("isolation_machines") or []),
                "compound_lifts_json": json.dumps(s.get("compound_lifts") or []),
                "sandow_report_json": json.dumps(body.get("sandow_report") or {}),
            }
        )

        plan_id = str(body.get("plan_id") or uuid.uuid4())
        plan_rows = [
            {
                "plan_id": plan_id,
                "quarter_label": quarter_label,
                "created_at": now_iso,
                "day_name": ex.get("day_name", "Day 1"),
                "exercise_name": ex.get("exercise_name", "Exercise"),
                "category": ex.get("category", "compound"),
                "target_muscles_csv": ex.get("target_muscles_csv", "chest"),
                "sets": ex.get("sets", 3),
                "reps_range": ex.get("reps_range", "8-12"),
                "rest_seconds": ex.get("rest_seconds", 90),
                "notes": ex.get("notes", ""),
            }
            for ex in training_plan
            if isinstance(ex, dict)
        ]
        saved_plan = repo.replace_training_plan(plan_rows)

        if s.get("bicep_left_cm") not in (None, "") and s.get("bicep_right_cm") not in (None, ""):
            avg_bicep: Any = round((float(s["bicep_left_cm"]) + float(s["bicep_right_cm"])) / 2.0, 2)
        else:
            avg_bicep = s.get("bicep_cm") or s.get("bicep_left_cm") or s.get("bicep_right_cm") or ""

        measurement_entry = repo.append_body_measurement(
            {
                "entry_id": str(uuid.uuid4()),
                "date_iso": today_iso,
                "weight_kg": s.get("weight_kg", ""),
                "neck_cm": s.get("neck_cm", ""),
                "chest_cm": s.get("chest_cm", ""),
                "waist_cm": s.get("waist_cm", ""),
                "hips_cm": s.get("hips_cm", ""),
                "bicep_cm": avg_bicep,
                "forearm_cm": s.get("forearm_cm", ""),
                "thigh_cm": s.get("thigh_cm", ""),
                "calf_cm": s.get("calf_cm", ""),
                "photo_drive_file_id": body.get("photo_drive_file_id", ""),
                "sandow_score_json": json.dumps(body.get("sandow_report") or {}),
            }
        )

        log_event(
            level="INFO",
            action="intake.approve_and_save_plan",
            message="Approved and saved quarterly TrainingPlan (+90d next intake due)",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={"goal": safe_goal, "exercises": len(saved_plan), "next_intake_due": next_due_iso},
            sheet_repo=repo,
            write_sheet=True,
        )

        return jsonify(
            {
                "correlation_id": cid,
                "profile": profile_row,
                "training_plan": saved_plan,
                "measurement_entry": measurement_entry,
                "intake_reminder": {
                    "quarterly_due": False,
                    "needs_initial_intake": False,
                    "next_intake_due": next_due_iso,
                    "last_intake_date": today_iso,
                },
            }
        )

    # ------------------------ Lifts & Muscle Heatmap Routes ------------------------

    @app.post("/api/lifts/log")
    @login_required_api
    def api_lifts_log() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        body = request.get_json(silent=True) or {}
        repo = _get_repo()

        exercise_name = str(body.get("exercise_name") or "").strip()
        if not exercise_name:
            return _api_error("exercise_name is required.", 400, cid=cid)

        resolved_ts = utc_now_iso()
        if body.get("timestamp_iso"):
            try:
                parsed = datetime.fromisoformat(str(body["timestamp_iso"]).strip().replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                resolved_ts = parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            except ValueError:
                pass

        sec = body.get("muscle_groups_secondary")
        sec_csv = ",".join(sec) if isinstance(sec, list) else str(body.get("muscle_groups_secondary_csv") or "")

        rpe_raw = body.get("rpe")
        rpe_val: Any = ""
        if rpe_raw not in (None, ""):
            try:
                rpe_val = float(rpe_raw)
            except (TypeError, ValueError):
                rpe_val = ""

        entry = repo.append_lift_log(
            {
                "log_id": str(uuid.uuid4()),
                "timestamp_iso": resolved_ts,
                "session_id": body.get("session_id") or f"session-{resolved_ts[:10]}",
                "exercise_name": exercise_name,
                "muscle_group_primary": str(body.get("muscle_group_primary") or "chest").strip().lower(),
                "muscle_groups_secondary_csv": sec_csv,
                "set_number": int(body.get("set_number") or 1),
                "reps": int(body.get("reps") or 0),
                "weight_kg": round(float(body.get("weight_kg") or 0.0), 2),
                "rpe": rpe_val,
                "rest_seconds_taken": int(body.get("rest_seconds_taken") or 0),
                "notes": str(body.get("notes") or ""),
            }
        )

        rolling_10d = repo.get_rolling_muscle_volume(10)

        log_event(
            level="INFO",
            action="lifts.log_set",
            message=f"Logged set for {exercise_name}",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={
                "muscle_group_primary": entry["muscle_group_primary"],
                "reps": entry["reps"],
                "weight_kg": entry["weight_kg"],
            },
            sheet_repo=repo,
            write_sheet=True,
        )

        return jsonify(
            {
                "correlation_id": cid,
                "entry": entry,
                "rolling_10d_muscles": rolling_10d,
            }
        )

    @app.get("/api/lifts/muscle-heatmap")
    @login_required_api
    def api_lifts_muscle_heatmap() -> Response:
        cid = correlation_id_var.get() or new_correlation_id()
        try:
            days = max(1, min(365, int(request.args.get("days", "10"))))
        except ValueError:
            days = 10
        rolling = _get_repo().get_rolling_muscle_volume(days)
        return jsonify({"correlation_id": cid, **rolling})

    # ------------------------ Nutrition Routes ------------------------

    @app.post("/api/nutrition/estimate")
    @login_required_api
    def api_nutrition_estimate() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        assert user is not None
        body = request.get_json(silent=True) or {}

        meal_type = _sanitize_meal_type(body.get("meal_type"))
        text_desc = str(body.get("text_description") or "").strip()
        raw_image = _DATA_URI_PREFIX_RE.sub("", str(body.get("image_base64") or "").strip())
        if not text_desc and not raw_image:
            return _api_error("Provide a meal photo, a text description, or both.", 400, cid=cid)

        mime_candidate = str(body.get("mime_type") or "image/jpeg").strip().lower()
        safe_mime = mime_candidate if mime_candidate in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"

        profile = _get_repo().get_profile() or {}
        raw_goal = str(profile.get("goal") or "").strip().lower()
        safe_goal = raw_goal if raw_goal in VALID_GOALS else None

        ai_resp = _get_adk().estimate_nutrition(
            {
                "meal_type": meal_type,
                "text_description": text_desc or None,
                "image_base64": raw_image or None,
                "mime_type": safe_mime,
                "user_goal": safe_goal,
            },
            user_email=user["email"],
            user_id=user["user_id"],
            correlation_id=cid,
        )

        log_event(
            level="INFO",
            action="nutrition.estimate",
            message=f"Estimated {ai_resp.get('input_mode', 'text')} meal macros (preview ready)",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={
                "meal_type": meal_type,
                "has_photo": bool(raw_image),
                "has_text": bool(text_desc),
                "total_calories": ai_resp.get("total_calories"),
            },
        )
        return jsonify({"correlation_id": cid, "estimate": ai_resp})

    @app.post("/api/nutrition/log")
    @login_required_api
    def api_nutrition_log() -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        body = request.get_json(silent=True) or {}
        repo = _get_repo()

        description = str(body.get("description") or "").strip()[:200]
        if not description:
            return _api_error("Meal description is required.", 400, cid=cid)

        meal_type = _sanitize_meal_type(body.get("meal_type"))
        raw_image = _DATA_URI_PREFIX_RE.sub("", str(body.get("image_base64") or "").strip())
        mime_candidate = str(body.get("mime_type") or "image/jpeg").strip().lower()
        safe_mime = mime_candidate if mime_candidate in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"

        photo_drive_file_id = str(body.get("photo_drive_file_id") or "").strip()
        if raw_image and not photo_drive_file_id:
            photo_drive_file_id = repo.save_photo_to_drive(raw_image, mime_type=safe_mime, category="meal")

        req_mode = str(body.get("input_mode") or "").strip().lower()
        input_mode = req_mode if req_mode in ("photo", "text") else ("photo" if (photo_drive_file_id or raw_image) else "text")

        resolved_ts = utc_now_iso()
        if body.get("timestamp_iso"):
            try:
                parsed = datetime.fromisoformat(str(body["timestamp_iso"]).strip().replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                resolved_ts = parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            except ValueError:
                pass
        elif body.get("date_iso") and _ISO_DATE_RE.match(str(body["date_iso"]).strip()):
            date_str = str(body["date_iso"]).strip()
            now_iso = utc_now_iso()
            resolved_ts = now_iso if date_str == now_iso[:10] else f"{date_str}T{now_iso[11:]}"

        try:
            conf = round(max(0.0, min(1.0, float(body.get("confidence", 1.0)))), 2)
        except (TypeError, ValueError):
            conf = 1.0

        detected_items = _sanitize_detected_items(body.get("detected_items"))
        assumptions = [str(a).strip() for a in (body.get("assumptions") or []) if str(a).strip()]

        entry = repo.append_nutrition_log(
            {
                "entry_id": str(uuid.uuid4()),
                "timestamp_iso": resolved_ts,
                "meal_type": meal_type,
                "input_mode": input_mode,
                "description": description,
                "calories": _sanitize_macro_num(body.get("calories"), 0.0),
                "protein_g": _sanitize_macro_num(body.get("protein_g"), 0.0),
                "carbs_g": _sanitize_macro_num(body.get("carbs_g"), 0.0),
                "fat_g": _sanitize_macro_num(body.get("fat_g"), 0.0),
                "fiber_g": _sanitize_macro_num(body.get("fiber_g"), 0.0),
                "confidence": conf,
                "raw_ai_json": json.dumps(
                    {
                        "photo_drive_file_id": photo_drive_file_id or None,
                        "detected_items": detected_items,
                        "assumptions": assumptions,
                        "user_edited": bool(body.get("user_edited")),
                        "has_text": bool(body.get("has_text")),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            }
        )

        log_event(
            level="INFO",
            action="nutrition.save_entry",
            message=f"Saved confirmed {entry['meal_type']} meal to NutritionLogs",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={
                "entry_id": entry["entry_id"],
                "meal_type": entry["meal_type"],
                "calories": entry["calories"],
                "photo_drive_file_id": photo_drive_file_id or None,
            },
            sheet_repo=repo,
            write_sheet=True,
        )
        return jsonify({"correlation_id": cid, "entry": entry})

    @app.get("/api/nutrition/logs")
    @login_required_api
    def api_nutrition_logs_by_date() -> Response:
        cid = correlation_id_var.get() or new_correlation_id()
        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        date_iso = str(request.args.get("date") or today_iso).strip()[:10]
        start_bound = request.args.get("start_iso") or date_iso
        end_bound = request.args.get("end_iso") or date_iso

        entries = _get_repo().get_nutrition_range(start_bound, end_bound)
        entries.sort(key=lambda r: str(r.get("timestamp_iso") or ""))
        return jsonify(
            {
                "correlation_id": cid,
                "date_iso": date_iso,
                "entries": entries,
                "totals": _summarize_nutrition_entries(entries),
            }
        )

    @app.put("/api/nutrition/<entry_id>")
    @login_required_api
    def api_nutrition_update(entry_id: str) -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        body = request.get_json(silent=True) or {}
        repo = _get_repo()

        description = str(body.get("description") or "").strip()[:200]
        if not description:
            return _api_error("Meal description cannot be empty.", 400, cid=cid)

        patch: dict[str, Any] = {
            "meal_type": _sanitize_meal_type(body.get("meal_type")),
            "description": description,
            "calories": _sanitize_macro_num(body.get("calories"), 0.0),
            "protein_g": _sanitize_macro_num(body.get("protein_g"), 0.0),
            "carbs_g": _sanitize_macro_num(body.get("carbs_g"), 0.0),
            "fat_g": _sanitize_macro_num(body.get("fat_g"), 0.0),
            "fiber_g": _sanitize_macro_num(body.get("fiber_g"), 0.0),
        }

        try:
            existing_rows = repo.get_rows("NutritionLogs")
            current = next((r for r in existing_rows if str(r.get("entry_id")).strip() == entry_id.strip()), None)
            if current:
                try:
                    meta = json.loads(current.get("raw_ai_json") or "{}")
                    if not isinstance(meta, dict):
                        meta = {}
                except ValueError:
                    meta = {}
                if isinstance(body.get("detected_items"), list):
                    meta["detected_items"] = _sanitize_detected_items(body["detected_items"])
                meta["user_edited"] = True
                meta["edited_at"] = utc_now_iso()
                patch["raw_ai_json"] = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))

            updated = repo.update_nutrition_log(entry_id, patch)
        except KeyError:
            return _api_error(f"Nutrition entry not found: {entry_id}", 404, cid=cid)

        log_event(
            level="INFO",
            action="nutrition.update_entry",
            message="Updated meal entry in NutritionLogs",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={"entry_id": entry_id, "calories": updated.get("calories")},
            sheet_repo=repo,
            write_sheet=True,
        )
        return jsonify({"correlation_id": cid, "entry": updated})

    @app.delete("/api/nutrition/<entry_id>")
    @login_required_api
    def api_nutrition_delete(entry_id: str) -> tuple[Response, int] | Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        repo = _get_repo()
        try:
            res = repo.delete_nutrition_log(entry_id)
        except KeyError:
            return _api_error(f"Nutrition entry not found: {entry_id}", 404, cid=cid)

        log_event(
            level="INFO",
            action="nutrition.delete_entry",
            message="Deleted meal entry from NutritionLogs",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={"entry_id": entry_id},
            sheet_repo=repo,
            write_sheet=True,
        )
        return jsonify({"correlation_id": cid, "deleted": True, "entry_id": res["entry_id"]})

    # ------------------------ Analytics Routes ------------------------

    @app.get("/api/analytics/data")
    @login_required_api
    def api_analytics_data() -> Response:
        cid = correlation_id_var.get() or new_correlation_id()
        range_key = str(request.args.get("range", "30d")).strip().lower()
        days_map: dict[str, int | None] = {"14d": 14, "30d": 30, "90d": 90, "1y": 365, "all": None}
        resolved_range = range_key if range_key in days_map else "30d"
        days = days_map[resolved_range]

        repo = _get_repo()
        tomorrow_iso = _add_days_iso(1)
        lift_logs = repo.get_lifts_last_n_days(days) if days else repo.get_rows("LiftLogs")
        nutrition_logs = (
            repo.get_nutrition_range(_add_days_iso(-days), tomorrow_iso)
            if days
            else repo.get_rows("NutritionLogs")
        )
        body_measurements = repo.get_rows("BodyMeasurements")
        analytics_snapshots = repo.get_analytics_snapshots(50)
        rolling_10d = repo.get_rolling_muscle_volume(10)

        return jsonify(
            {
                "correlation_id": cid,
                "range_key": resolved_range,
                "lift_logs": lift_logs,
                "nutrition_logs": nutrition_logs,
                "body_measurements": body_measurements,
                "analytics_snapshots": analytics_snapshots,
                "rolling_10d_muscles": rolling_10d,
            }
        )

    @app.post("/api/analytics/assess")
    @login_required_api
    def api_analytics_assess() -> Response:
        started = time.perf_counter()
        cid = correlation_id_var.get() or new_correlation_id()
        user = get_session_user()
        assert user is not None
        body = request.get_json(silent=True) or {}
        repo = _get_repo()

        range_key = str(body.get("range_key") or "90d").strip().lower()
        req_horizon = str(body.get("horizon") or "short_term").strip().lower()
        resolved_horizon = req_horizon if req_horizon in ("short_term", "mid_term", "long_term") else "short_term"

        profile = repo.get_profile() or {}
        raw_goal = str(profile.get("goal") or "").strip().lower()
        resolved_goal = raw_goal if raw_goal in VALID_GOALS else "gain_visual_muscle"

        try:
            sandow_report = json.loads(profile.get("sandow_report_json") or "{}")
            if not isinstance(sandow_report, dict):
                sandow_report = {}
        except ValueError:
            sandow_report = {}

        safe_profile = {
            "goal": resolved_goal,
            "height_cm": profile.get("height_cm") or None,
            "weight_kg": profile.get("weight_kg") or None,
            "wrist_cm": profile.get("wrist_cm") or None,
            "hours_per_week": profile.get("hours_per_week") or None,
            "equipment": profile.get("equipment") or None,
            "last_intake_date": profile.get("last_intake_date") or None,
            "next_intake_due": profile.get("next_intake_due") or None,
            "sandow_harmony_score": sandow_report.get("harmony_score"),
            "lagging_areas": sandow_report.get("lagging_areas") or [],
            "recommended_focus_muscles": sandow_report.get("recommended_focus_muscles") or [],
        }

        lifts_365d = repo.get_lifts_last_n_days(365)
        rolling_10d = repo.get_rolling_muscle_volume(10)
        lifts_for_backend = [
            {
                "timestamp_iso": r.get("timestamp_iso"),
                "session_id": r.get("session_id"),
                "exercise_name": r.get("exercise_name"),
                "muscle_group_primary": r.get("muscle_group_primary"),
                "muscle_groups_secondary_csv": r.get("muscle_groups_secondary_csv"),
                "reps": _sanitize_macro_num(r.get("reps")),
                "weight_kg": _sanitize_macro_num(r.get("weight_kg")),
                "rpe": float(r["rpe"]) if r.get("rpe") not in (None, "") else None,
            }
            for r in lifts_365d[-450:]
        ]
        lifts_summary = {
            "lift_logs": lifts_for_backend,
            "window_14d": _summarize_lifts_window(lifts_365d, 14),
            "window_90d": _summarize_lifts_window(lifts_365d, 90),
            "window_365d": _summarize_lifts_window(lifts_365d, 365),
            "rolling_10d_effective_sets": {
                m: stats["effective_sets"]
                for m, stats in (rolling_10d.get("muscles") or {}).items()
                if stats.get("effective_sets", 0) > 0
            },
        }

        nutrition_90d = repo.get_nutrition_range(_add_days_iso(-90), _add_days_iso(1))
        nut_14 = _summarize_nutrition_window(nutrition_90d, 14)
        nut_30 = _summarize_nutrition_window(nutrition_90d, 30)
        nut_90 = _summarize_nutrition_window(nutrition_90d, 90)
        nutrition_summary = {
            "avg_daily_calories": nut_30["avg_daily_calories"] or nut_90["avg_daily_calories"],
            "avg_daily_protein_g": nut_30["avg_daily_protein_g"] or nut_90["avg_daily_protein_g"],
            "avg_daily_carbs_g": nut_30["avg_daily_carbs_g"] or nut_90["avg_daily_carbs_g"],
            "avg_daily_fat_g": nut_30["avg_daily_fat_g"] or nut_90["avg_daily_fat_g"],
            "avg_daily_fiber_g": nut_30["avg_daily_fiber_g"] or nut_90["avg_daily_fiber_g"],
            "last_14d": nut_14,
            "last_30d": nut_30,
            "last_90d": nut_90,
            "total_meals_logged_90d": len(nutrition_90d),
        }

        measurements_history = _sanitize_measurements_for_analytics(repo.get_body_measurements(100))

        adk_resp = _get_adk().assess_analytics(
            {
                "current_goal": resolved_goal,
                "lifts_summary": lifts_summary,
                "nutrition_summary": nutrition_summary,
                "measurements_history": measurements_history,
                "profile_context": safe_profile,
            },
            user_email=user["email"],
            user_id=user["user_id"],
            correlation_id=cid,
        )

        persisted_metrics = {
            **(adk_resp.get("metrics") or {}),
            "assessment": {
                "snapshot_id": adk_resp.get("snapshot_id"),
                "generated_at": adk_resp.get("generated_at"),
                "current_goal": adk_resp.get("current_goal") or resolved_goal,
                "range_key": range_key,
                "short_term": adk_resp.get("short_term"),
                "mid_term": adk_resp.get("mid_term"),
                "long_term": adk_resp.get("long_term"),
                "key_trends": adk_resp.get("key_trends") or [],
                "plateau_warnings": adk_resp.get("plateau_warnings") or [],
                "next_week_adjustments": adk_resp.get("next_week_adjustments") or [],
                "action_items": adk_resp.get("action_items") or [],
            },
        }

        snapshot_row = repo.append_analytics_snapshot(
            {
                "snapshot_id": adk_resp.get("snapshot_id") or str(uuid.uuid4()),
                "generated_at": adk_resp.get("generated_at") or utc_now_iso(),
                "horizon": resolved_horizon,
                "summary_md": _build_combined_analytics_md(adk_resp),
                "recommendations_json": json.dumps(adk_resp.get("action_items") or [], ensure_ascii=False),
                "metrics_json": json.dumps(persisted_metrics, ensure_ascii=False),
            }
        )

        log_event(
            level="INFO",
            action="analytics.generate",
            message="Generated multi-horizon AI progress assessment and persisted to AnalyticsSnapshots",
            status="ok",
            correlation_id=cid,
            duration_ms=int((time.perf_counter() - started) * 1000),
            metadata={"snapshot_id": snapshot_row["snapshot_id"], "goal": resolved_goal},
            sheet_repo=repo,
            write_sheet=True,
        )

        return jsonify(
            {
                "correlation_id": cid,
                "snapshot": snapshot_row,
                "recommendations": adk_resp.get("action_items") or [],
                "metrics": adk_resp.get("metrics") or {},
                "full_assessment": adk_resp,
            }
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")), debug=os.getenv("ENVIRONMENT") == "local")
