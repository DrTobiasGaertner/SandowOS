# SandowOS

**SandowOS** is a 4-page personal fitness, classical proportion (Eugen Sandow Grecian Ideal), strength logging, nutrition tracking, and longitudinal AI coaching web application built on **Google Workspace (Apps Script + Per-User Google Sheets)** and a **Python 3.12 Google Agent Development Kit (ADK) + FastAPI** backend deployed on **Google Cloud Run**.

---

## Architecture Overview

```mermaid
flowchart LR
    U["User Browser\n(Tailwind CSS + Chart.js + SVG Mannequin)"]
    GAS["Google Apps Script Web App\n(executeAs: USER_ACCESSING)"]
    Sheet["User's Private Google Sheet\n(Auto-created in User's Drive)"]
    Drive["User's Google Drive\n(Physique & Meal Photos)"]
    CR["Cloud Run: ADK + FastAPI\n(Python 3.12)"]
    Agents["Google ADK Multi-Agent System\nOrchestrator -> Intake / Vision / Nutrition / Analytics"]
    CL["Google Cloud Logging\n(Structured JSON stdout)"]
    CentralSheet["Optional Central _Logs Sheet\n(Anonymized user_hash only)"]

    U <-->|"google.script.run"| GAS
    GAS <-->|"Per-user OAuth"| Sheet
    GAS -->|"DriveApp / drive.file"| Drive
    GAS -->|"HTTPS + Bearer OIDC ID Token\n+ X-Correlation-ID"| CR
    CR -->|"Verify Google OIDC JWT"| CR
    CR --> Agents
    CR -->|"Structured JSON (no PII/base64/tokens)"| CL
    CR -.->|"Optional telemetry sink"| CentralSheet
```

### Core Architectural Principles
1. **Zero Central Fitness PII Database**: Each user's fitness records live in a dedicated Google Sheet (`SandowOS_DB`) inside a `SandowOS Fitness Data` folder (with a `SandowOS_Photos` subfolder for physique and meal photos) automatically created inside **their own Google Drive** on first login.
2. **4-Page Web App (Google Apps Script HTML Service)**:
   - **Intake & Plan (`PageIntake.html`)**: Quarterly anthropometric measurements, goal & equipment profiling, physique photo evaluation, Eugen Sandow Grecian Ideal score, and AI-generated quarterly `TrainingPlan`.
   - **Lifts (`PageLifts.html`)**: Session logger tied to the active `TrainingPlan`, live rest timer, RPE/weight/reps tracking, and interactive SVG mannequin muscle targeting.
   - **Nutrition (`PageNutrition.html`)**: Photo-based or text-based meal logging powered by Gemini multimodal ADK agents with macro targets and daily intake tracking.
   - **Analytics (`PageAnalytics.html`)**: Short-term (7–14d), mid-term (30–90d), and long-term (90d+) progress charts (Chart.js), muscle volume/gap mannequin heatmap, and AI coaching snapshots.
3. **Google SSO & Verified Backend Auth**:
   - Apps Script runs as `USER_ACCESSING` and fetches an OIDC ID token via `ScriptApp.getIdentityToken()` (requiring the `openid` scope), or accepts a Google Identity Services (GIS) ID token.
   - The Python FastAPI backend cryptographically verifies every token with `google.oauth2.id_token.verify_oauth2_token` against `GOOGLE_OAUTH_CLIENT_IDS`.
4. **Privacy-First Structured Central Logging**:
   - Every request generates or propagates an `X-Correlation-ID` across Apps Script and FastAPI.
   - All Python logs are emitted as single-line Cloud Logging–compatible JSON to `stdout`.
   - User emails are hashed with SHA-256 (16-char hex prefix with configurable `LOG_HASH_SALT`) into `user_hash`.
   - Base64 image payloads, data URIs, raw JWTs/OAuth tokens, and raw email strings are automatically scrubbed and never written to central logs.

---

## Monorepo Structure

```text
sandow-os/
├── README.md
├── .env.example
├── .gitignore
├── adk_backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
│       ├── __init__.py
│       ├── main.py                  # FastAPI app, middleware, REST endpoints, /api/v1/logs
│       ├── auth.py                  # Google OIDC / GIS JWT verification
│       ├── logging_utils.py         # Cloud Logging JSON formatter, correlation_id, SHA-256 hash, redaction
│       ├── models.py                # Pydantic v2 API contracts
│       ├── agents/
│       │   ├── __init__.py
│       │   ├── orchestrator.py      # ADK Root Orchestrator + Runner / InMemorySessionService
│       │   ├── intake_agent.py      # Quarterly intake & training plan ADK agent
│       │   ├── sandow_vision_agent.py # Multimodal physique proportion ADK agent
│       │   ├── nutrition_agent.py   # Multimodal photo/text meal macro ADK agent
│       │   └── analytics_agent.py   # Short/mid/long-term coaching analytics ADK agent
│       └── tools/
│           ├── __init__.py
│           ├── sandow_ratios.py     # Deterministic Eugen Sandow Grecian Ideal calculator
│           └── sheet_schemas.py     # Canonical 7-tab Google Sheet schema contract
└── apps_script/
    ├── appsscript.json              # Apps Script manifest & least-privilege OAuth scopes
    ├── Code.gs                      # Web App entry point (doGet) & RPC controllers
    ├── Auth.gs                      # OIDC identity token & user context helpers
    ├── SheetRepo.gs                 # Auto-provisioning per-user Google Sheet + CRUD
    ├── AdkClient.gs                 # Authenticated Cloud Run API client
    ├── Logger.gs                    # Structured per-sheet & central-backend logging
    ├── Index.html                   # SPA shell (Tailwind CSS + Chart.js CDN)
    ├── Styles.html                  # Theme styling & interactive mannequin CSS
    ├── App.html                     # Vanilla JS state, router, charts, image resizer
    ├── PageIntake.html              # Page 1: Quarterly intake, Sandow report & plan
    ├── PageLifts.html               # Page 2: Workout logger, rest timer & mannequin
    ├── PageNutrition.html           # Page 3: Photo/text meal logger & macro dashboard
    ├── PageAnalytics.html           # Page 4: Multi-horizon Chart.js & AI coaching
    └── MannequinSvg.html            # Front/back interactive anatomical SVG mannequin
```

---

## Canonical Google Sheet Schema

The single source of truth for the per-user Google Sheet schema is defined in [`adk_backend/app/tools/sheet_schemas.py`](adk_backend/app/tools/sheet_schemas.py) and mirrored in [`apps_script/SheetRepo.gs`](apps_script/SheetRepo.gs). Every user's spreadsheet contains exactly 7 tabs:

### 1. `Profile`
Stores the latest user configuration, baseline anthropometric measurements, equipment profile, and Sandow report (1 active row per user, upserted on intake/profile updates).

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `user_id` | string | Stable Google `sub` or hashed user identifier |
| 2 | `email` | string | User's own Google email (stored **only** in the user's private sheet; never centrally logged) |
| 3 | `updated_at` | ISO-8601 UTC | Last profile update timestamp |
| 4 | `last_intake_date` | YYYY-MM-DD | Date of most recent quarterly intake |
| 5 | `next_intake_due` | YYYY-MM-DD | Recommended next quarterly reassessment (+90 days) |
| 6 | `goal` | enum | `lose_weight` \| `get_fit` \| `get_athletic` \| `gain_visual_muscle` |
| 7 | `height_cm` | float | Standing height in centimeters |
| 8 | `weight_kg` | float | Body weight in kilograms |
| 9 | `neck_cm` | float | Neck circumference (cm) |
| 10 | `chest_cm` | float | Chest circumference at nipple line (cm) |
| 11 | `waist_cm` | float | Waist circumference at navel (cm) |
| 12 | `hips_cm` | float | Hip / glute circumference (cm) |
| 13 | `bicep_left_cm` | float | Left flexed upper arm circumference (cm) |
| 14 | `bicep_right_cm` | float | Right flexed upper arm circumference (cm) |
| 15 | `forearm_cm` | float | Forearm circumference (cm) |
| 16 | `thigh_cm` | float | Mid-thigh circumference (cm) |
| 17 | `calf_cm` | float | Calf circumference (cm) |
| 18 | `wrist_cm` | float | Wrist circumference (cm) — primary anchor for Sandow Grecian Ideal ratios |
| 19 | `hours_per_week` | float | Weekly training hours available (e.g., `4.5`) |
| 20 | `equipment` | enum | `none` \| `home_gym` \| `full_gym` |
| 21 | `isolation_machines_json` | JSON array | Available isolation machines (e.g. `["cable_crossover","leg_curl","lateral_raise_machine"]`) |
| 22 | `compound_lifts_json` | JSON array | Preferred/available compound lifts (e.g. `["bench_press","back_squat","pull_up"]`) |
| 23 | `sandow_report_json` | JSON object | Full deterministic + AI Sandow proportion report & lagging muscle priorities |

### 2. `TrainingPlan`
Stores the active quarterly training split prescribed by the Intake ADK Agent.

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `plan_id` | string (UUID) | Plan identifier |
| 2 | `quarter_label` | string | e.g., `2026-Q4` |
| 3 | `created_at` | ISO-8601 UTC | Generation timestamp |
| 4 | `day_name` | string | e.g., `Day 1 — Upper Symmetry` |
| 5 | `exercise_name` | string | Exercise display name |
| 6 | `category` | enum | `compound` \| `isolation` |
| 7 | `target_muscles_csv` | CSV string | Comma-separated canonical muscle IDs (e.g., `chest,shoulders,triceps`) |
| 8 | `sets` | int | Prescribed working sets |
| 9 | `reps_range` | string | e.g., `8-12` or `5` |
| 10 | `rest_seconds` | int | Prescribed rest period in seconds |
| 11 | `notes` | string | Coaching cues / tempo / Sandow emphasis rationale |

### 3. `LiftLogs`
Append-only log of individual working sets recorded during training sessions.

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `log_id` | string (UUID) | Unique set record ID |
| 2 | `timestamp_iso` | ISO-8601 UTC | Set completion timestamp |
| 3 | `session_id` | string | Groups sets from one workout session |
| 4 | `exercise_name` | string | Exercise performed |
| 5 | `muscle_group_primary` | string | Primary canonical muscle group (e.g., `chest`) |
| 6 | `muscle_groups_secondary_csv` | CSV string | Secondary canonical muscle groups (e.g., `triceps,shoulders`) |
| 7 | `set_number` | int | 1-indexed set number |
| 8 | `reps` | int | Completed repetitions |
| 9 | `weight_kg` | float | Load in kilograms (`0` for bodyweight) |
| 10 | `rpe` | float | Rate of Perceived Exertion (`1.0`–`10.0`) |
| 11 | `rest_seconds_taken` | int | Actual rest taken before/after set (seconds) |
| 12 | `notes` | string | Optional set note |

### 4. `NutritionLogs`
Append-only log of meals estimated by the ADK Nutrition Agent from photos or text.

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `entry_id` | string (UUID) | Unique meal log ID |
| 2 | `timestamp_iso` | ISO-8601 UTC | Meal timestamp |
| 3 | `meal_type` | string | `breakfast` \| `lunch` \| `dinner` \| `snack` \| `pre_workout` \| `post_workout` |
| 4 | `input_mode` | enum | `photo` \| `text` |
| 5 | `description` | string | Human-readable meal summary |
| 6 | `calories` | float | Estimated kcal |
| 7 | `protein_g` | float | Estimated protein (g) |
| 8 | `carbs_g` | float | Estimated carbohydrates (g) |
| 9 | `fat_g` | float | Estimated total fat (g) |
| 10 | `fiber_g` | float | Estimated dietary fiber (g) |
| 11 | `confidence` | float | AI confidence score (`0.0`–`1.0`) |
| 12 | `raw_ai_json` | JSON object | Structured item breakdown & assumptions from Nutrition Agent (no base64 images) |

### 5. `BodyMeasurements`
Longitudinal anthropometric measurements & Drive photo references for tracking Sandow proportion progress.

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `entry_id` | string (UUID) | Unique check-in ID |
| 2 | `date_iso` | YYYY-MM-DD | Measurement date |
| 3 | `weight_kg` | float | Body weight (kg) |
| 4 | `neck_cm` | float | Neck (cm) |
| 5 | `chest_cm` | float | Chest (cm) |
| 6 | `waist_cm` | float | Waist (cm) |
| 7 | `hips_cm` | float | Hips (cm) |
| 8 | `bicep_cm` | float | Average flexed bicep circumference (cm) |
| 9 | `forearm_cm` | float | Forearm (cm) |
| 10 | `thigh_cm` | float | Thigh (cm) |
| 11 | `calf_cm` | float | Calf (cm) |
| 12 | `photo_drive_file_id` | string | Google Drive file ID in the user's private `SandowOS Photos` folder |
| 13 | `sandow_score_json` | JSON object | Snapshot of Sandow Harmony Score & per-part deltas |

### 6. `AnalyticsSnapshots`
Cached multi-horizon coaching reports generated by the Analytics ADK Agent.

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `snapshot_id` | string (UUID) | Snapshot ID |
| 2 | `generated_at` | ISO-8601 UTC | Generation timestamp |
| 3 | `horizon` | enum | `short_term` \| `mid_term` \| `long_term` |
| 4 | `summary_md` | Markdown | Coaching synthesis narrative |
| 5 | `recommendations_json` | JSON array | Prioritized actionable coaching recommendations |
| 6 | `metrics_json` | JSON object | Aggregated KPIs (weekly volume, muscle heatmap, macro adherence, Sandow delta) |

### 7. `Logs`
Structured operational audit & telemetry log (present in each user's Sheet and mirrored in the optional central `_Logs` admin Sheet with anonymized `user_hash`).

| # | Column | Type | Allowed Values / Notes |
|---|---|---|---|
| 1 | `timestamp_iso` | ISO-8601 UTC | Event timestamp |
| 2 | `level` | enum | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` |
| 3 | `component` | enum | `apps_script` \| `adk_backend` |
| 4 | `user_hash` | string | 16-char SHA-256 hex prefix of normalized email (never raw email) |
| 5 | `action` | string | Operation identifier (e.g., `intake.evaluate`, `nutrition.analyze`) |
| 6 | `correlation_id` | string (UUID) | End-to-end trace ID propagated via `X-Correlation-ID` |
| 7 | `duration_ms` | int | Operation latency in milliseconds |
| 8 | `status` | string | `ok` \| `error` \| `unauthorized` \| `rate_limited` |
| 9 | `message` | string | Redacted human-readable event summary |
| 10 | `metadata_json` | JSON object | Sanitized structured metadata (guaranteed free of tokens/base64/emails) |

---

## Local Development & Testing (`adk_backend`)

```bash
cd adk_backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

cp ../.env.example ../.env
# Edit ../.env with GEMINI_API_KEY (or Vertex AI config), GEMINI_MODEL (default gemini-3.5-flash),
# GEMINI_ANALYTICS_MODEL (default gemini-3.5-pro), and AUTH_MODE

.venv/bin/pytest -v
.venv/bin/uvicorn app.main:app --reload --port 8080
```

Verify health & schema contract:
```bash
curl -s http://localhost:8080/health
curl -s http://localhost:8080/v1/schemas
```

### FastAPI Endpoints
| Method & Path | Purpose |
|---|---|
| `GET /health` | Service health, configured Gemini models, `AUTH_MODE`, and session store |
| `GET /v1/schemas` | Canonical 7-tab Google Sheet schema contract |
| `POST /v1/intake/chat` | Stateful conversational intake interviewer + quarterly `TrainingPlan` generator |
| `POST /v1/intake/sandow-assess` | Deterministic Eugen Sandow Grecian Ideal ratios + optional multimodal physique vision |
| `POST /v1/nutrition/estimate` | Multimodal meal photo and/or text macro estimation |
| `POST /v1/analytics/assess` | Short-term (14d), mid-term (90d), and long-term (3–12m) progress coach + 3 action items |
| `POST /v1/logs/ingest` | Batched Apps Script structured log ingestion into Cloud Logging & optional central `_Logs` Sheet |

---

## Deploying `adk_backend` to Google Cloud Run

```bash
cd adk_backend
gcloud run deploy sandow-os-adk \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "ENVIRONMENT=production,GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID,GOOGLE_CLOUD_LOCATION=us-central1,GOOGLE_OAUTH_CLIENT_IDS=YOUR_CLIENT_ID.apps.googleusercontent.com" \
  --set-secrets "LOG_HASH_SALT=sandow-log-hash-salt:latest"
```

> **Note on Auth**: `--allow-unauthenticated` permits HTTPS ingress from Google Apps Script's `UrlFetchApp`, while `app/auth.py` enforces cryptographic Google OIDC ID token verification on every `/api/v1/*` route.

---

## Deploying `apps_script`

1. Create a Google Apps Script project and link it to your GCP project (so `ScriptApp.getIdentityToken()` issues tokens with your GCP OAuth Client ID).
2. Configure Apps Script **Script Properties** (`Project Settings -> Script Properties`):
   - `ADK_BASE_URL`: Your Cloud Run service URL (e.g., `https://sandow-os-adk-xxxx-uc.a.run.app`)
   - `ADK_API_KEY`: Shared secret matching backend `APP_SHARED_SECRET` (for `X-App-Signature` HMAC signing & `/v1/logs/ingest`)
   - `LOG_HASH_SALT`: Same salt value as backend (optional; keeps `user_hash` identical across Apps Script and Python)
   - `ADK_MAX_PAYLOAD_BYTES`: Optional max outbound JSON size in bytes (default `6291456` / 6 MB)
3. Push files using [`clasp`](https://github.com/google/clasp) or paste into the Apps Script editor:
   ```bash
   cd apps_script
   clasp push
   ```
4. Deploy as a **Web App**:
   - **Execute as**: `User accessing the web app` (required so each user's Sheet is created in their own Google Drive)
   - **Who has access**: `Anyone with Google account` (or your Workspace organization)

---

## Security & Privacy Guardrails

- **No raw PII in central logs**: `logging_utils.py` hashes emails into a 16-character SHA-256 prefix (`user_hash`) and strips email addresses found in arbitrary metadata/messages.
- **No base64 images or raw tokens logged**: Recursive redaction catches `data:image/...;base64,`, large base64 strings, JWTs (`eyJ...`), `Bearer` tokens, and sensitive key names before serialization.
- **Least-privilege Drive scope**: Uses `https://www.googleapis.com/auth/drive.file` so SandowOS can only access spreadsheets and physique photos it creates itself.
- **Non-medical fitness framing**: Vision and coaching agents strictly provide fitness, training, and classical symmetry coaching—not medical diagnoses.
