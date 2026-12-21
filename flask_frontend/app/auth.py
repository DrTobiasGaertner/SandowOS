"""Google OAuth 2.0 SSO (Authlib) & server-side Fernet-encrypted token store.

Requests least-privilege scopes:
  - openid
  - email
  - profile
  - https://www.googleapis.com/auth/drive.file
  - https://www.googleapis.com/auth/spreadsheets

To prevent browser 4 KB cookie truncation/dropping of OAuth tokens and Drive
metadata, the Flask session cookie stores ONLY a short opaque session ID (`sid`)
and minimal user display metadata (< 450 bytes). The full OAuth token bundle
(`access_token`, `refresh_token`, `expires_at`, `scopes`, and Drive IDs cache) is
Fernet-encrypted (derived from `FLASK_SECRET_KEY`) and stored server-side in
`/tmp/sandowos_sessions/<sid>.tok` (shared across all Gunicorn workers/threads
within the container, atomic writes, 0600 permissions, automatic TTL pruning).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from authlib.integrations.flask_client import OAuth
from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, current_app, g, has_request_context, jsonify, redirect, request, session, url_for
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials

from app.logger import correlation_id_var, hash_user_email, log_event, redact_string, user_hash_var


class OAuthReauthRequired(PermissionError):
    """Raised when Google OAuth credentials are expired/invalid and require fresh sign-in."""

SSO_ONLY_SCOPES: list[str] = [
    "openid",
    "email",
    "profile",
]

OAUTH_SCOPES: list[str] = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/spreadsheets",
]

GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"

SESSION_ID_KEY = "sid"
SESSION_USER_KEY = "sandow_user"
SESSION_CREDS_ENC_KEY = "sandow_creds_enc"  # Legacy cookie fallback key (read-only migration)
SESSION_DRIVE_CACHE_KEY = "sandow_drive_cache"

DEFAULT_TOKEN_STORE_DIR = Path(os.getenv("SESSION_STORE_DIR", "/tmp/sandowos_sessions"))
TOKEN_TTL_SECONDS = 14 * 24 * 60 * 60  # 14 days
REFRESH_BUFFER_SECONDS = 60
_SID_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_JWT_LOOKALIKE_RE = re.compile(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")

# Thread-safe in-memory Fernet-encrypted token cache (shared across all threads in the single Gunicorn worker)
_MEMORY_TOKEN_LOCK = threading.Lock()
_MEMORY_TOKEN_STORE: dict[tuple[str, str], str] = {}

oauth = OAuth()


def _record_auth_failure(reason: str, **details: Any) -> None:
    if has_request_context():
        g._auth_failure_reason = reason
        g._auth_failure_details = dict(details)


def _clear_auth_failure() -> None:
    if has_request_context():
        g.pop("_auth_failure_reason", None)
        g.pop("_auth_failure_details", None)


def get_last_auth_failure() -> tuple[str | None, dict[str, Any]]:
    if not has_request_context():
        return None, {}
    reason = getattr(g, "_auth_failure_reason", None)
    details = getattr(g, "_auth_failure_details", None)
    return (str(reason) if reason else None, dict(details) if isinstance(details, dict) else {})


def get_storage_mode(app: Flask | None = None) -> str:
    """Return active storage mode: `'local'` when `STORAGE_MODE=local`, else `'sheets'`."""
    cfg = app.config if app is not None else current_app.config
    configured = cfg.get("STORAGE_MODE")
    raw = configured if configured is not None else os.getenv("STORAGE_MODE", "sheets")
    return "local" if str(raw or "sheets").strip().lower() == "local" else "sheets"


def is_local_storage_mode(app: Flask | None = None) -> bool:
    return get_storage_mode(app) == "local"


def init_oauth(app: Flask) -> None:
    """Register the Google OpenID Connect / OAuth 2.0 client on the Flask app."""
    oauth.init_app(app)
    oauth._clients.pop("google", None)
    local_mode = is_local_storage_mode(app)
    scopes = SSO_ONLY_SCOPES if local_mode else OAUTH_SCOPES
    authorize_params: dict[str, str] = (
        {"prompt": "select_account"}
        if local_mode
        else {
            "prompt": "select_account consent",
            "access_type": "offline",
            "include_granted_scopes": "true",
        }
    )
    oauth.register(
        name="google",
        overwrite=True,
        client_id=app.config.get("GOOGLE_CLIENT_ID") or os.getenv("GOOGLE_CLIENT_ID", ""),
        client_secret=app.config.get("GOOGLE_CLIENT_SECRET") or os.getenv("GOOGLE_CLIENT_SECRET", ""),
        server_metadata_url=GOOGLE_DISCOVERY_URL,
        authorize_params=authorize_params,
        client_kwargs={
            "scope": " ".join(scopes),
        },
    )


def _get_store_dir() -> Path:
    configured = current_app.config.get("SESSION_STORE_DIR")
    store_dir = Path(configured) if configured else DEFAULT_TOKEN_STORE_DIR
    store_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(store_dir, 0o700)
    except OSError:
        pass
    return store_dir


def _token_file_path(sid: str) -> Path | None:
    if not sid or not _SID_RE.match(sid):
        return None
    return _get_store_dir() / f"{sid}.tok"


def _get_fernet() -> Fernet:
    """Derive a deterministic 32-byte Fernet key from `FLASK_SECRET_KEY`."""
    secret = (
        current_app.config.get("SECRET_KEY")
        or os.getenv("FLASK_SECRET_KEY")
        or "dev-only-insecure-secret-change-me"
    )
    digest = hashlib.sha256(f"sandowos-session-fernet:{secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token_bundle(bundle: dict[str, Any]) -> str:
    raw = json.dumps(bundle, separators=(",", ":")).encode("utf-8")
    return _get_fernet().encrypt(raw).decode("ascii")


def decrypt_token_bundle(encrypted: str | None) -> dict[str, Any] | None:
    if not encrypted:
        return None
    try:
        decrypted = _get_fernet().decrypt(encrypted.encode("ascii"))
        parsed = json.loads(decrypted.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (InvalidToken, ValueError, TypeError):
        return None


def _write_server_token_bundle(sid: str, bundle: dict[str, Any]) -> None:
    path = _token_file_path(sid)
    if path is None:
        raise ValueError("Invalid session ID for token storage.")
    payload = encrypt_token_bundle({**bundle, "_stored_at": time.time()})
    cache_key = (str(path.parent), sid)
    with _MEMORY_TOKEN_LOCK:
        _MEMORY_TOKEN_STORE[cache_key] = payload
    fd, tmp_name = tempfile.mkstemp(prefix=f".{sid}.", suffix=".tmp", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_server_token_bundle_with_reason(sid: str | None) -> tuple[dict[str, Any] | None, str]:
    if not sid:
        return None, "missing_sid_cookie"
    path = _token_file_path(sid)
    if path is None:
        return None, "invalid_sid_cookie"
    cache_key = (str(path.parent), sid)
    with _MEMORY_TOKEN_LOCK:
        raw = _MEMORY_TOKEN_STORE.get(cache_key)
    if raw is None:
        if not path.is_file():
            return None, "token_not_found_in_store"
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except OSError:
            return None, "token_store_read_error"
        with _MEMORY_TOKEN_LOCK:
            _MEMORY_TOKEN_STORE[cache_key] = raw
    bundle = decrypt_token_bundle(raw)
    if not bundle:
        return None, "token_decrypt_failed"
    stored_at = bundle.get("_stored_at")
    if isinstance(stored_at, (int, float)) and (time.time() - stored_at) > TOKEN_TTL_SECONDS:
        _delete_server_token_bundle(sid)
        return None, "session_ttl_expired"
    return bundle, "ok"


def _read_server_token_bundle(sid: str | None) -> dict[str, Any] | None:
    bundle, _reason = _read_server_token_bundle_with_reason(sid)
    return bundle


def _delete_server_token_bundle(sid: str | None) -> None:
    if not sid:
        return
    path = _token_file_path(sid)
    if path is not None:
        with _MEMORY_TOKEN_LOCK:
            _MEMORY_TOKEN_STORE.pop((str(path.parent), sid), None)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _load_active_token_bundle_with_reason() -> tuple[dict[str, Any] | None, str]:
    sid = session.get(SESSION_ID_KEY)
    read_reason = "missing_sid_cookie"
    if isinstance(sid, str):
        bundle, read_reason = _read_server_token_bundle_with_reason(sid)
        if bundle is not None:
            return bundle, "ok"
    # Backwards-compatible read of legacy encrypted-cookie sessions (and transparent migration)
    legacy = decrypt_token_bundle(session.get(SESSION_CREDS_ENC_KEY))
    if legacy and legacy.get("access_token"):
        new_sid = sid if isinstance(sid, str) and _SID_RE.match(sid) else secrets.token_urlsafe(32)
        session[SESSION_ID_KEY] = new_sid
        session.pop(SESSION_CREDS_ENC_KEY, None)
        _write_server_token_bundle(new_sid, legacy)
        return legacy, "ok"
    return None, read_reason


def _load_active_token_bundle() -> dict[str, Any] | None:
    bundle, _reason = _load_active_token_bundle_with_reason()
    return bundle


def _save_active_token_bundle(bundle: dict[str, Any]) -> str:
    sid = session.get(SESSION_ID_KEY)
    if not isinstance(sid, str) or not _SID_RE.match(sid):
        sid = secrets.token_urlsafe(32)
        session[SESSION_ID_KEY] = sid
    _write_server_token_bundle(sid, bundle)
    return sid


def get_session_drive_cache() -> dict[str, str]:
    bundle = _load_active_token_bundle()
    if bundle and isinstance(bundle.get("drive_cache"), dict):
        return {str(k): str(v) for k, v in bundle["drive_cache"].items() if v}
    return {}


def update_session_drive_cache(cache_patch: dict[str, str]) -> None:
    if not cache_patch:
        return
    bundle = _load_active_token_bundle()
    if not bundle:
        return
    existing = dict(bundle.get("drive_cache") or {})
    allowed_keys = ("spreadsheet_id", "data_folder_id", "photos_folder_id", "spreadsheet_url", "folder_url")
    updated = {**existing, **{k: v for k, v in cache_patch.items() if k in allowed_keys and v}}
    if updated != existing:
        bundle["drive_cache"] = updated
        _save_active_token_bundle(bundle)


def compute_initials(display_name: str) -> str:
    parts = [p for p in (display_name or "").strip().split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    if parts:
        return parts[0][:2].upper()
    return "SO"


def _parse_scopes(raw_scopes: Any) -> list[str]:
    if isinstance(raw_scopes, list):
        cleaned = [str(s).strip() for s in raw_scopes if str(s).strip()]
        return cleaned or list(OAUTH_SCOPES)
    if isinstance(raw_scopes, str) and raw_scopes.strip():
        return [s.strip() for s in raw_scopes.split() if s.strip()]
    return list(OAUTH_SCOPES)


def _extract_expires_at(token_response: dict[str, Any]) -> float | None:
    raw_at = token_response.get("expires_at")
    if raw_at is not None:
        try:
            val = float(raw_at)
            if val > 0:
                return val
        except (ValueError, TypeError):
            pass
    raw_in = token_response.get("expires_in")
    if raw_in is not None:
        try:
            secs = float(raw_in)
            if secs > 0:
                return time.time() + secs
        except (ValueError, TypeError):
            pass
    return None


def store_oauth_session(token_response: dict[str, Any], userinfo: dict[str, Any]) -> dict[str, Any]:
    """Persist verified user identity in cookie and OAuth access/refresh tokens server-side."""
    email = str(userinfo.get("email") or "").strip().lower()
    sub = str(userinfo.get("sub") or "").strip()
    if not email:
        raise ValueError("Google OAuth did not return a verified email address.")

    access_token = str(token_response.get("access_token") or "").strip()
    if not access_token:
        raise ValueError("Google OAuth token response did not include an access_token.")
    if _JWT_LOOKALIKE_RE.match(access_token):
        raise ValueError("Refusing to store an OIDC id_token JWT in place of an OAuth access_token.")

    user_hash = hash_user_email(email)
    display_name = str(userinfo.get("name") or email.split("@")[0]).strip()
    avatar_url = str(userinfo.get("picture") or "").strip()

    user_obj = {
        "user_id": sub or user_hash,
        "email": email,
        "user_hash": user_hash,
        "display_name": display_name,
        "avatar_url": avatar_url,
        "initials": compute_initials(display_name),
    }

    # Only carry over a prior refresh_token if it belonged to the SAME user account
    prior_user = session.get(SESSION_USER_KEY)
    prior_bundle = _load_active_token_bundle() or {}
    same_user = isinstance(prior_user, dict) and str(prior_user.get("email") or "").lower() == email
    refresh_token = token_response.get("refresh_token") or (prior_bundle.get("refresh_token") if same_user else None)

    expires_at = _extract_expires_at(token_response)
    expiry_iso = (
        datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat()
        if expires_at is not None
        else None
    )
    granted_scopes = _parse_scopes(token_response.get("scope"))

    # Remove old server token file if switching accounts so old tokens never linger
    old_sid = session.get(SESSION_ID_KEY)
    if old_sid and not same_user:
        _delete_server_token_bundle(old_sid)

    new_sid = secrets.token_urlsafe(32)
    token_bundle = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": expires_at,
        "expiry_iso": expiry_iso,
        "scopes": granted_scopes,
        "drive_cache": dict(prior_bundle.get("drive_cache") or {}) if same_user else {},
    }
    _write_server_token_bundle(new_sid, token_bundle)

    # Scrub any stale Authlib `_state_google_*` or legacy token keys so cookie stays tiny (<450 bytes)
    for key in list(session.keys()):
        if key.startswith("_state_") or key in (SESSION_CREDS_ENC_KEY, SESSION_DRIVE_CACHE_KEY):
            session.pop(key, None)

    session.permanent = True
    session[SESSION_ID_KEY] = new_sid
    session[SESSION_USER_KEY] = user_obj
    user_hash_var.set(user_hash)

    log_event(
        level="INFO",
        action="auth.store_oauth_session",
        message="Stored OAuth access token in server-side session store",
        status="ok",
        user_hash=user_hash,
        metadata={
            "has_access_token": True,
            "has_refresh_token": bool(refresh_token),
            "has_expires_at": expires_at is not None,
            "granted_scopes": granted_scopes,
            "has_drive_scope": any("drive" in s for s in granted_scopes),
            "has_sheets_scope": any("spreadsheets" in s for s in granted_scopes),
        },
    )
    return user_obj


def clear_oauth_session() -> None:
    _delete_server_token_bundle(session.get(SESSION_ID_KEY))
    session.pop(SESSION_ID_KEY, None)
    session.pop(SESSION_USER_KEY, None)
    session.pop(SESSION_CREDS_ENC_KEY, None)
    session.pop(SESSION_DRIVE_CACHE_KEY, None)
    session.clear()


def get_session_user() -> dict[str, Any] | None:
    user = session.get(SESSION_USER_KEY)
    if isinstance(user, dict) and user.get("email"):
        user_hash_var.set(user.get("user_hash") or hash_user_email(user["email"]))
        return user
    return None


def _bundle_expiry_to_naive_utc(bundle: dict[str, Any]) -> datetime | None:
    expires_at = bundle.get("expires_at")
    if expires_at is not None:
        try:
            return datetime.fromtimestamp(float(expires_at), tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, TypeError, OSError):
            pass
    expiry_iso = bundle.get("expiry_iso")
    if expiry_iso:
        try:
            parsed = datetime.fromisoformat(str(expiry_iso))
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            pass
    return None


def persist_refreshed_credentials(creds: Credentials) -> None:
    """Persist refreshed `access_token`, `refresh_token`, and `expires_at` into server-side store."""
    bundle = _load_active_token_bundle()
    if not bundle:
        return
    new_expires_at: float | None = None
    new_expiry_iso: str | None = None
    if creds.expiry is not None:
        aware = (
            creds.expiry.replace(tzinfo=timezone.utc)
            if creds.expiry.tzinfo is None
            else creds.expiry.astimezone(timezone.utc)
        )
        new_expires_at = aware.timestamp()
        new_expiry_iso = aware.isoformat()

    updated_bundle = {
        **bundle,
        "access_token": creds.token,
        "refresh_token": creds.refresh_token or bundle.get("refresh_token"),
        "expires_at": new_expires_at,
        "expiry_iso": new_expiry_iso,
        "scopes": list(creds.scopes) if creds.scopes else bundle.get("scopes", list(OAUTH_SCOPES)),
    }
    _save_active_token_bundle(updated_bundle)


def get_user_google_credentials(
    *,
    force_refresh: bool = False,
    raise_on_auth_error: bool = False,
) -> Credentials | None:
    """Reconstruct and refresh the signed-in user's Google OAuth credentials for Drive/Sheets.

    Only invokes `creds.refresh(Request())` when `creds.expired and creds.refresh_token`
    (or `force_refresh and creds.refresh_token`). If expired without a refresh token,
    clears session and raises `OAuthReauthRequired` (when `raise_on_auth_error=True`)
    or returns `None` so callers redirect cleanly to `/login` instead of raising 500 `RefreshError`.
    """
    _clear_auth_failure()
    bundle, bundle_reason = _load_active_token_bundle_with_reason()
    if not bundle:
        _record_auth_failure(bundle_reason)
        if raise_on_auth_error:
            raise OAuthReauthRequired(f"No active Google OAuth session ({bundle_reason}). Please sign in.")
        return None

    access_token = str(bundle.get("access_token") or "").strip()
    if not access_token or _JWT_LOOKALIKE_RE.match(access_token):
        _record_auth_failure("invalid_stored_access_token", has_access_token=bool(access_token))
        log_event(
            level="WARNING",
            action="auth.invalid_stored_token",
            message="Stored OAuth access token is missing or malformed; clearing session",
            status="unauthorized",
        )
        clear_oauth_session()
        if raise_on_auth_error:
            raise OAuthReauthRequired("Invalid Google OAuth session token. Please sign in again.")
        return None

    expiry_dt = _bundle_expiry_to_naive_utc(bundle)
    scopes = _parse_scopes(bundle.get("scopes"))
    client_id = (current_app.config.get("GOOGLE_CLIENT_ID") or os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (current_app.config.get("GOOGLE_CLIENT_SECRET") or os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()

    creds = Credentials(
        token=access_token,
        refresh_token=bundle.get("refresh_token"),
        token_uri=GOOGLE_TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=scopes,
        expiry=expiry_dt,
    )

    if creds.expired and creds.refresh_token:
        should_refresh = True
    elif force_refresh and creds.refresh_token:
        should_refresh = True
    elif creds.expired or force_refresh:
        failure_reason = (
            "access_token_expired_no_refresh_token"
            if creds.expired
            else "force_refresh_requested_no_refresh_token"
        )
        _record_auth_failure(
            failure_reason,
            creds_expired=bool(creds.expired),
            force_refresh=bool(force_refresh),
            has_refresh_token=False,
        )
        log_event(
            level="WARNING",
            action="auth.token_expired_no_refresh",
            message=f"Google OAuth refresh unavailable ({failure_reason}): no refresh_token is stored",
            status="unauthorized",
            metadata={
                "reason": failure_reason,
                "creds_expired": bool(creds.expired),
                "force_refresh": bool(force_refresh),
                "has_refresh_token": False,
            },
        )
        clear_oauth_session()
        if raise_on_auth_error:
            raise OAuthReauthRequired("Google session expired and no refresh token is available. Please sign in again.")
        return None
    else:
        should_refresh = False

    if should_refresh:
        try:
            creds.refresh(GoogleAuthRequest())
            persist_refreshed_credentials(creds)
            log_event(
                level="INFO",
                action="auth.token_refresh",
                message="Refreshed user Google OAuth access token",
                status="ok",
                metadata={"forced": force_refresh},
            )
        except (RefreshError, Exception) as exc:
            _record_auth_failure(
                "token_refresh_failed",
                exception_type=type(exc).__name__,
                error_detail=redact_string(str(exc)),
                force_refresh=bool(force_refresh),
                has_refresh_token=True,
            )
            log_event(
                level="WARNING",
                action="auth.token_refresh",
                message=f"Google OAuth token refresh failed: {type(exc).__name__}: {exc}",
                status="unauthorized",
                metadata={
                    "reason": "token_refresh_failed",
                    "exception_type": type(exc).__name__,
                    "force_refresh": bool(force_refresh),
                },
            )
            clear_oauth_session()
            if raise_on_auth_error:
                raise OAuthReauthRequired("Google session refresh failed. Please sign in again.") from exc
            return None

    return creds


def resolve_oauth_redirect_uri() -> str:
    """Return verbatim `OAUTH_REDIRECT_URI` when configured, else external `/auth/callback` URL."""
    explicit = (os.getenv("OAUTH_REDIRECT_URI") or "").strip()
    if explicit:
        return explicit
    return url_for("auth_callback", _external=True)


def start_google_oauth_redirect(redirect_uri: str | None = None) -> Any:
    """Start Google OAuth 2.0 authorization, always showing account picker (and offline consent in sheets mode)."""
    target_uri = redirect_uri or resolve_oauth_redirect_uri()
    if is_local_storage_mode():
        return oauth.google.authorize_redirect(
            target_uri,
            prompt="select_account",
        )
    return oauth.google.authorize_redirect(
        target_uri,
        access_type="offline",
        prompt="select_account consent",
        include_granted_scopes="true",
    )


def has_valid_session() -> bool:
    """Verify the signed-in Google SSO session (and live Drive/Sheets OAuth token in `sheets` mode)."""
    user = get_session_user()
    if not user:
        return False
    if is_local_storage_mode():
        _clear_auth_failure()
        bundle, reason = _load_active_token_bundle_with_reason()
        if not bundle:
            _record_auth_failure(reason)
            return False
        return True
    return get_user_google_credentials() is not None


def complete_google_oauth_callback() -> dict[str, Any]:
    """Complete Google OAuth token exchange using the exact same redirect URI as `/login/google`."""
    expected_redirect_uri = resolve_oauth_redirect_uri()
    state = request.args.get("state") or request.form.get("state")
    if state:
        state_key = f"_state_google_{state}"
        state_entry = session.get(state_key)
        if isinstance(state_entry, dict) and isinstance(state_entry.get("data"), dict):
            # Guarantee redirect_uri used in token exchange matches OAUTH_REDIRECT_URI / callback verbatim
            state_entry["data"]["redirect_uri"] = expected_redirect_uri
            session.modified = True
    return oauth.google.authorize_access_token()


def login_required_api(view_fn: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator enforcing an authenticated Google OAuth session on `/api/*` endpoints."""

    @wraps(view_fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        user = get_session_user()
        cookie_name = current_app.config.get("SESSION_COOKIE_NAME", "sandowos_session")
        has_session_cookie = cookie_name in request.cookies
        has_sid = bool(session.get(SESSION_ID_KEY))
        if not user:
            session_ok = False
            reason = "missing_session_user_no_cookie" if not has_session_cookie else "missing_session_user"
            failure_details: dict[str, Any] = {}
        else:
            session_ok = has_valid_session()
            reason, failure_details = get_last_auth_failure()
        if not user or not session_ok:
            cid = correlation_id_var.get() or "none"
            resolved_reason = reason or "unknown_auth_failure"
            log_event(
                level="WARNING",
                action="auth.api_unauthorized",
                message=f"Returning 401 on {request.path}: reason={resolved_reason}",
                status="unauthorized",
                correlation_id=cid,
                metadata={
                    "path": request.path,
                    "method": request.method,
                    "reason": resolved_reason,
                    "storage_mode": get_storage_mode(),
                    "has_session_cookie": has_session_cookie,
                    "has_session_user": bool(user),
                    "has_sid": has_sid,
                    "pid": os.getpid(),
                    **failure_details,
                },
            )
            clear_oauth_session()
            return (
                jsonify(
                    {
                        "error": "Authentication required. Please sign in with Google.",
                        "code": "unauthorized",
                        "reason": resolved_reason,
                        "login_url": url_for("login_page"),
                        "correlation_id": cid,
                    }
                ),
                401,
            )
        return view_fn(*args, **kwargs)

    return wrapped


def login_required_page(view_fn: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator redirecting unauthenticated browser page visits to `/login`."""

    @wraps(view_fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if not has_valid_session():
            clear_oauth_session()
            return redirect(url_for("login_page", next=request.path))
        return view_fn(*args, **kwargs)

    return wrapped
