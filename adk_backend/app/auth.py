"""Authentication & identity verification for SandowOS FastAPI backend.

Supports configurable `AUTH_MODE`:
- `google_id_token` (default): Cryptographically verifies Google OIDC / GIS ID tokens
  via `google.oauth2.id_token.verify_oauth2_token`.
- `app_signature`: Verifies Apps Script server-to-server `X-App-Signature` headers
  (supports both HMAC-SHA256 signed requests with replay window via `X-App-Timestamp`
  and constant-time shared API key verification).
- `either`: Accepts either a valid Google ID token OR a valid `X-App-Signature`.
- `dev_bypass`: Strictly restricted to `ENVIRONMENT=local` for offline development.

Raw tokens, secrets, signatures, and raw emails are never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from enum import StrEnum
from functools import lru_cache

from fastapi import Depends, Header, HTTPException, Request, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pydantic import BaseModel

from app.logging_utils import hash_user_email, log_event, user_hash_var

logger = logging.getLogger("sandowos.auth")

_VALID_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
_DEFAULT_SIGNATURE_MAX_AGE_SECONDS = 300


class AuthMode(StrEnum):
    GOOGLE_ID_TOKEN = "google_id_token"
    APP_SIGNATURE = "app_signature"
    EITHER = "either"
    DEV_BYPASS = "dev_bypass"


class AuthenticatedUser(BaseModel):
    user_id: str
    email: str
    user_hash: str
    auth_method: str
    name: str | None = None
    picture: str | None = None
    hosted_domain: str | None = None


@lru_cache(maxsize=1)
def _google_request_adapter() -> google_requests.Request:
    return google_requests.Request()


def get_auth_mode() -> AuthMode:
    raw = os.getenv("AUTH_MODE", AuthMode.GOOGLE_ID_TOKEN.value).strip().lower()
    try:
        return AuthMode(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Server auth misconfiguration: invalid AUTH_MODE '{raw}'.",
        ) from exc


def _allowed_client_ids() -> list[str]:
    raw = os.getenv("GOOGLE_OAUTH_CLIENT_IDS", "")
    return [cid.strip() for cid in raw.split(",") if cid.strip()]


def _extract_bearer_token(authorization: str | None, x_user_id_token: str | None) -> str | None:
    if x_user_id_token and x_user_id_token.strip():
        return x_user_id_token.strip()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        return token or None
    return None


def compute_app_signature(
    *,
    secret: str,
    timestamp: str,
    method: str,
    path: str,
    user_email: str = "",
) -> str:
    """Compute canonical HMAC-SHA256 signature for Apps Script server-to-server calls."""
    canonical = f"{timestamp}.{method.upper()}.{path}.{user_email.strip().lower()}"
    digest = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_google_id_token(raw_token: str) -> AuthenticatedUser:
    """Cryptographically verify a Google OIDC ID token and return AuthenticatedUser."""
    client_ids = _allowed_client_ids()
    if not client_ids:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server auth misconfiguration: GOOGLE_OAUTH_CLIENT_IDS is empty.",
        )

    last_error: Exception | None = None
    claims: dict | None = None

    for audience in client_ids:
        try:
            claims = id_token.verify_oauth2_token(
                raw_token,
                _google_request_adapter(),
                audience=audience,
            )
            break
        except ValueError as exc:
            last_error = exc

    if claims is None:
        log_event(
            logger,
            level="WARNING",
            action="auth.verify_google_id_token",
            message="Rejected Google ID token during cryptographic verification",
            status="unauthorized",
            metadata={"reason": type(last_error).__name__ if last_error else "invalid_audience"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google ID token.",
        )

    issuer = claims.get("iss")
    if issuer not in _VALID_ISSUERS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Untrusted token issuer.",
        )

    email = claims.get("email")
    email_verified = claims.get("email_verified", False)
    subject = claims.get("sub")
    if not email or not email_verified or not subject:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google ID token is missing a verified email or subject claim.",
        )

    allowed_hd = os.getenv("ALLOWED_GOOGLE_HD", "").strip().lower()
    token_hd = (claims.get("hd") or "").strip().lower()
    if allowed_hd and token_hd != allowed_hd:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is outside the allowed Google Workspace domain.",
        )

    user_hash = hash_user_email(email)
    user_hash_var.set(user_hash)

    return AuthenticatedUser(
        user_id=str(subject),
        email=email,
        user_hash=user_hash,
        auth_method="google_id_token",
        name=claims.get("name"),
        picture=claims.get("picture"),
        hosted_domain=token_hd or None,
    )


def verify_app_signature(
    *,
    signature_header: str,
    request: Request,
    timestamp_header: str | None = None,
    user_email_header: str | None = None,
    user_id_header: str | None = None,
) -> AuthenticatedUser:
    """Verify Apps Script server-to-server `X-App-Signature` header.

    Supports two forms:
    1. Signed HMAC-SHA256 (`X-App-Timestamp` + `X-App-Signature: sha256=<hex>`)
    2. Direct shared secret / API key (`X-App-Signature: <APP_SHARED_SECRET>`)
    """
    shared_secret = (os.getenv("APP_SHARED_SECRET") or os.getenv("ADK_API_KEY") or "").strip()
    if not shared_secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server auth misconfiguration: APP_SHARED_SECRET / ADK_API_KEY is empty.",
        )

    provided = signature_header.strip()
    user_email = (user_email_header or "").strip().lower()
    max_age = int(os.getenv("APP_SIGNATURE_MAX_AGE_SECONDS", str(_DEFAULT_SIGNATURE_MAX_AGE_SECONDS)))

    valid = False
    if timestamp_header:
        try:
            ts_int = int(timestamp_header.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-App-Timestamp header.",
            ) from exc

        if abs(int(time.time()) - ts_int) > max_age:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Expired X-App-Signature timestamp.",
            )

        expected = compute_app_signature(
            secret=shared_secret,
            timestamp=str(ts_int),
            method=request.method,
            path=request.url.path,
            user_email=user_email,
        )
        expected_bare = expected.removeprefix("sha256=")
        valid = hmac.compare_digest(provided, expected) or hmac.compare_digest(provided, expected_bare)
    else:
        valid = hmac.compare_digest(provided, shared_secret)

    if not valid:
        log_event(
            logger,
            level="WARNING",
            action="auth.verify_app_signature",
            message="Rejected invalid X-App-Signature header",
            status="unauthorized",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-App-Signature credential.",
        )

    effective_email = user_email or "apps-script@service.local"
    user_hash = hash_user_email(effective_email)
    user_hash_var.set(user_hash)

    return AuthenticatedUser(
        user_id=(user_id_header or "").strip() or f"gas-{user_hash}",
        email=effective_email,
        user_hash=user_hash,
        auth_method="app_signature",
    )


async def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id_token: str | None = Header(default=None, alias="X-User-Id-Token"),
    x_app_signature: str | None = Header(default=None, alias="X-App-Signature"),
    x_app_timestamp: str | None = Header(default=None, alias="X-App-Timestamp"),
    x_user_email: str | None = Header(default=None, alias="X-User-Email"),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
) -> AuthenticatedUser:
    """FastAPI dependency enforcing configurable authentication on all protected routes."""
    mode = get_auth_mode()
    token = _extract_bearer_token(authorization, x_user_id_token)

    if mode == AuthMode.DEV_BYPASS:
        if os.getenv("ENVIRONMENT", "production").lower() != "local":
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="AUTH_MODE=dev_bypass is forbidden outside ENVIRONMENT=local.",
            )
        dev_email = (x_user_email or os.getenv("AUTH_DEV_EMAIL", "dev@example.com")).strip().lower()
        dev_hash = hash_user_email(dev_email)
        user_hash_var.set(dev_hash)
        return AuthenticatedUser(
            user_id=f"local-dev-{dev_hash}",
            email=dev_email,
            user_hash=dev_hash,
            auth_method="dev_bypass",
            name="Local Developer",
        )

    if mode == AuthMode.GOOGLE_ID_TOKEN:
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing Authorization Bearer Google ID token.",
            )
        return verify_google_id_token(token)

    if mode == AuthMode.APP_SIGNATURE:
        if not x_app_signature:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing X-App-Signature header.",
            )
        return verify_app_signature(
            signature_header=x_app_signature,
            request=request,
            timestamp_header=x_app_timestamp,
            user_email_header=x_user_email,
            user_id_header=x_user_id,
        )

    # AuthMode.EITHER
    if token:
        return verify_google_id_token(token)
    if x_app_signature:
        return verify_app_signature(
            signature_header=x_app_signature,
            request=request,
            timestamp_header=x_app_timestamp,
            user_email_header=x_user_email,
            user_id_header=x_user_id,
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required: provide Authorization Bearer Google ID token or X-App-Signature.",
    )


CurrentUserDep = Depends(get_current_user)
