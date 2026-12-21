"""Authenticated HTTP client for the SandowOS Python ADK Cloud Run backend.

Connects to `ADK_BASE_URL` (default: `https://sandow-os-adk-gwp7owlkoq-uc.a.run.app`) using:
  - Server-side `ADK_API_KEY` HMAC-SHA256 signing (`X-App-Signature` + `X-App-Timestamp` +
    `X-User-Email` + `X-User-Id`), matching `adk_backend/app/auth.py` byte-for-byte.
  - Optional Cloud Run service-to-service OIDC ID token fetched via
    `google.oauth2.id_token.fetch_id_token` when `USE_CLOUD_RUN_ID_TOKEN=true`
    (attached via `X-Serverless-Authorization` by default, or `Authorization`).
  - Never exposes `ADK_API_KEY` or tokens to browser JS or structured logs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token

from app.logger import correlation_id_var, log_event, new_correlation_id

DEFAULT_ADK_BASE_URL = "https://sandow-os-adk-gwp7owlkoq-uc.a.run.app"
DEFAULT_MAX_PAYLOAD_BYTES = 6 * 1024 * 1024  # 6 MB
RETRYABLE_STATUS_CODES = (502, 503)


class AdkClientError(RuntimeError):
    """Error raised when the ADK backend returns an error or cannot be reached."""

    def __init__(self, message: str, *, status_code: int = 502, correlation_id: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.correlation_id = correlation_id


def compute_app_signature(
    *,
    secret: str,
    timestamp: str,
    method: str,
    path: str,
    user_email: str = "",
) -> str:
    """Compute canonical HMAC-SHA256 signature matching `adk_backend/app/auth.py`."""
    canonical = f"{timestamp}.{method.upper()}.{path}.{user_email.strip().lower()}"
    digest = hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class AdkClient:
    """HTTP client calling the remote SandowOS Cloud Run ADK API."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
        max_payload_bytes: int | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = (
            base_url
            or os.getenv("ADK_BASE_URL")
            or DEFAULT_ADK_BASE_URL
        ).strip().rstrip("/")
        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv("ADK_API_KEY") or os.getenv("APP_SHARED_SECRET") or "")
        ).strip()
        self.timeout_seconds = float(
            timeout_seconds
            if timeout_seconds is not None
            else os.getenv("ADK_TIMEOUT_SECONDS", "90")
        )
        self.max_payload_bytes = int(
            max_payload_bytes
            if max_payload_bytes is not None
            else os.getenv("ADK_MAX_PAYLOAD_BYTES", str(DEFAULT_MAX_PAYLOAD_BYTES))
        )
        self.use_cloud_run_id_token = (
            os.getenv("USE_CLOUD_RUN_ID_TOKEN", "false").strip().lower() in ("1", "true", "yes")
        )
        self.cloud_run_id_token_header = (
            os.getenv("CLOUD_RUN_ID_TOKEN_HEADER", "X-Serverless-Authorization").strip()
            or "X-Serverless-Authorization"
        )
        self._injected_client = http_client

    def _fetch_cloud_run_id_token(self) -> str | None:
        if not self.use_cloud_run_id_token:
            return None
        audience = (os.getenv("ADK_CLOUD_RUN_AUDIENCE") or self.base_url).strip()
        try:
            return google_id_token.fetch_id_token(GoogleAuthRequest(), audience)
        except Exception as exc:
            log_event(
                level="WARNING",
                action="adk.client.id_token",
                message=f"Could not fetch Cloud Run OIDC ID token: {type(exc).__name__}",
                status="warning",
            )
            return None

    def _build_headers(
        self,
        *,
        method: str,
        path: str,
        correlation_id: str,
        user_email: str = "",
        user_id: str = "",
        require_auth: bool = True,
    ) -> dict[str, str]:
        headers: dict[str, str] = {
            "X-Correlation-ID": correlation_id,
            "Accept": "application/json",
        }
        if not require_auth:
            return headers

        attached = False
        if self.api_key:
            ts = str(int(time.time()))
            headers["X-App-Timestamp"] = ts
            if user_email:
                headers["X-User-Email"] = user_email
            if user_id:
                headers["X-User-Id"] = user_id
            headers["X-App-Signature"] = compute_app_signature(
                secret=self.api_key,
                timestamp=ts,
                method=method,
                path=path,
                user_email=user_email,
            )
            attached = True

        cloud_run_token = self._fetch_cloud_run_id_token()
        if cloud_run_token:
            headers[self.cloud_run_id_token_header] = f"Bearer {cloud_run_token}"
            attached = True

        if not attached:
            raise AdkClientError(
                "ADK_API_KEY is not configured on the Flask frontend server.",
                status_code=500,
                correlation_id=correlation_id,
            )

        return headers

    def _request(
        self,
        path: str,
        method: str = "POST",
        body: dict[str, Any] | None = None,
        *,
        user_email: str = "",
        user_id: str = "",
        correlation_id: str | None = None,
        require_auth: bool = True,
        skip_log: bool = False,
    ) -> dict[str, Any]:
        cid = correlation_id or correlation_id_var.get() or new_correlation_id()
        upper_method = method.upper()
        started = time.perf_counter()

        raw_bytes: bytes | None = None
        payload_bytes_len = 0
        if body is not None and upper_method != "GET":
            raw_bytes = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_bytes_len = len(raw_bytes)
            if payload_bytes_len > self.max_payload_bytes:
                err_msg = (
                    f"Request payload ({payload_bytes_len // 1024} KB) exceeds max limit "
                    f"({self.max_payload_bytes // 1024} KB). Please upload a smaller image."
                )
                raise AdkClientError(err_msg, status_code=413, correlation_id=cid)

        last_response: httpx.Response | None = None
        last_exc: Exception | None = None

        for attempt in range(1, 3):  # Initial try + 1 retry on 502/503
            headers = self._build_headers(
                method=upper_method,
                path=path,
                correlation_id=cid,
                user_email=user_email,
                user_id=user_id,
                require_auth=require_auth,
            )
            if raw_bytes is not None:
                headers["Content-Type"] = "application/json"

            try:
                if self._injected_client is not None:
                    resp = self._injected_client.request(
                        upper_method,
                        f"{self.base_url}{path}",
                        headers=headers,
                        content=raw_bytes,
                        timeout=self.timeout_seconds,
                    )
                else:
                    with httpx.Client(timeout=self.timeout_seconds) as client:
                        resp = client.request(
                            upper_method,
                            f"{self.base_url}{path}",
                            headers=headers,
                            content=raw_bytes,
                        )
                last_response = resp
                if resp.status_code in RETRYABLE_STATUS_CODES and attempt < 2:
                    time.sleep(0.45)
                    continue
                break
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.45)
                    continue

        duration_ms = int((time.perf_counter() - started) * 1000)

        if last_response is None:
            if not skip_log:
                log_event(
                    level="ERROR",
                    action="adk.client.network_error",
                    message=f"Network error calling ADK {path}: {type(last_exc).__name__}",
                    status="error",
                    correlation_id=cid,
                    duration_ms=duration_ms,
                    metadata={"path": path, "method": upper_method},
                )
            raise AdkClientError(
                f"Could not reach SandowOS AI backend: {type(last_exc).__name__}",
                status_code=502,
                correlation_id=cid,
            )

        try:
            parsed = last_response.json()
        except ValueError:
            parsed = {"raw_error": last_response.text[:300]}

        if last_response.status_code < 200 or last_response.status_code >= 300:
            detail = parsed.get("error") or parsed.get("detail") or f"HTTP {last_response.status_code}"
            if not skip_log:
                log_event(
                    level="ERROR" if last_response.status_code >= 500 else "WARNING",
                    action="adk.client.http_error",
                    message=f"{upper_method} {path} failed with HTTP {last_response.status_code}: {detail}",
                    status="error",
                    correlation_id=cid,
                    duration_ms=duration_ms,
                    metadata={"path": path, "status_code": last_response.status_code, "payload_bytes": payload_bytes_len},
                )
            raise AdkClientError(
                f"ADK backend error ({last_response.status_code}): {detail}",
                status_code=last_response.status_code if last_response.status_code < 500 else 502,
                correlation_id=cid,
            )

        if not skip_log:
            log_event(
                level="INFO",
                action="adk.client.request",
                message=f"{upper_method} {path} -> {last_response.status_code}",
                status="ok",
                correlation_id=cid,
                duration_ms=duration_ms,
                metadata={"path": path, "status_code": last_response.status_code, "payload_bytes": payload_bytes_len},
            )
        return parsed

    def check_health(self, correlation_id: str | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            data = self._request(
                "/health",
                method="GET",
                correlation_id=correlation_id,
                require_auth=False,
                skip_log=True,
            )
            return {
                "ok": data.get("status") == "ok",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models": data.get("models"),
            }
        except Exception as exc:
            return {
                "ok": False,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "error": str(exc),
            }

    def intake_chat(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        return self._request("/v1/intake/chat", "POST", payload, user_email=user_email, user_id=user_id, correlation_id=correlation_id)

    def assess_sandow(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        return self._request("/v1/intake/sandow-assess", "POST", payload, user_email=user_email, user_id=user_id, correlation_id=correlation_id)

    def estimate_nutrition(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        return self._request("/v1/nutrition/estimate", "POST", payload, user_email=user_email, user_id=user_id, correlation_id=correlation_id)

    def assess_analytics(self, payload: dict[str, Any], *, user_email: str, user_id: str, correlation_id: str) -> dict[str, Any]:
        return self._request("/v1/analytics/assess", "POST", payload, user_email=user_email, user_id=user_id, correlation_id=correlation_id)

    def ingest_logs(self, entries: list[dict[str, Any]], *, user_email: str, user_id: str, correlation_id: str) -> bool:
        if not entries:
            return True
        try:
            self._request(
                "/v1/logs/ingest",
                "POST",
                {"entries": entries},
                user_email=user_email,
                user_id=user_id,
                correlation_id=correlation_id,
                skip_log=True,
            )
            return True
        except Exception:
            return False
