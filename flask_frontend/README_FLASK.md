# SandowOS Flask Frontend (`flask_frontend`)

A self-contained **Python 3.12 + Flask + Authlib + Gunicorn** Cloud Run web application replacing the Google Apps Script frontend for GCP organizations where Apps Script external requests or deployments are restricted.

It preserves the full 4-page SandowOS experience (**Intake**, **Track Lifts**, **Nutrition**, **Analytics**), stores each user's fitness records and compressed photos strictly in **their own Google Drive** (`SandowOS Fitness Data/SandowOS_DB` + `SandowOS_Photos`), and connects directly server-to-server to your existing ADK backend (`https://sandow-os-adk-gwp7owlkoq-uc.a.run.app`).

---

## Architecture & Security Highlights

- **Per-User OAuth 2.0 SSO (`app/auth.py`)**: Uses Authlib with Google OpenID Connect requesting only least-privilege scopes:
  - `openid`, `email`, `profile`
  - `https://www.googleapis.com/auth/drive.file`
  - `https://www.googleapis.com/auth/spreadsheets`
- **Encrypted Stateless Sessions**: OAuth `access_token` and `refresh_token` are encrypted with **Fernet (AES-128-CBC + HMAC-SHA256)** derived from `FLASK_SECRET_KEY` inside an `HttpOnly; Secure; SameSite=Lax` cookie, with automatic access-token refresh when expired.
- **Zero Client-Side Secrets**: `ADK_API_KEY`, `GOOGLE_CLIENT_SECRET`, and `FLASK_SECRET_KEY` live exclusively in Cloud Run Secret Manager bindings and are never sent to browser JavaScript (`static/app.js` only calls same-origin `/api/*` endpoints).
- **Direct ADK Integration (`app/adk_client.py`)**: Signs outbound requests to `ADK_BASE_URL` with HMAC-SHA256 (`X-App-Signature` + `X-App-Timestamp` + `X-User-Email` + `X-Correlation-ID`), plus optional Cloud Run IAM OIDC ID token (`google.oauth2.id_token.fetch_id_token`) via `USE_CLOUD_RUN_ID_TOKEN=true`.

---

## Step 1: Google Cloud OAuth 2.0 Client Setup

1. Open **Google Cloud Console -> APIs & Services -> Library** and make sure these APIs are enabled in your GCP project:
   - **Google Drive API** (`drive.googleapis.com`)
   - **Google Sheets API** (`sheets.googleapis.com`)
2. Open **APIs & Services -> OAuth consent screen**:
   - Choose **Internal** (recommended for Google Workspace orgs — skips Google verification review!) or **External** (add test users while in Testing mode).
   - App name: `SandowOS`
   - Add the 5 scopes:
     - `openid`
     - `.../auth/userinfo.email`
     - `.../auth/userinfo.profile`
     - `.../auth/drive.file`
     - `.../auth/spreadsheets`
3. Open **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID**:
   - **Application type**: `Web application`
   - **Name**: `SandowOS Web Frontend`
   - **Authorized JavaScript origins**:
     - `http://localhost:8080` *(for local development)*
     - `https://<YOUR_FLASK_CLOUD_RUN_URL>` *(add once Cloud Run prints your service URL in Step 2)*
   - **Authorized redirect URIs**:
     - `http://localhost:8080/auth/callback` *(for local development)*
     - `https://<YOUR_FLASK_CLOUD_RUN_URL>/auth/callback` *(exact path required by `app/main.py`)*
4. Copy the generated **Client ID** (`GOOGLE_CLIENT_ID`) and **Client Secret** (`GOOGLE_CLIENT_SECRET`).

> **Important (ADK Backend Auth Mode)**: Ensure your ADK Cloud Run service (`https://sandow-os-adk-gwp7owlkoq-uc.a.run.app`) has `AUTH_MODE=app_signature` or `AUTH_MODE=either` and that its `APP_SHARED_SECRET` / `ADK_API_KEY` Secret Manager value matches the `ADK_API_KEY` secret bound to this Flask frontend.

---

## Step 2: Deploy to Google Cloud Run

### Option A: Automated Build & Deploy (`deploy_cloud_run.sh`)

1. Generate a strong Flask session secret key:
   ```bash
   export FLASK_SECRET_KEY="$(openssl rand -hex 32)"
   export GOOGLE_CLIENT_ID="your-web-client-id.apps.googleusercontent.com"
   export GOOGLE_CLIENT_SECRET="GOCSPX-your-client-secret"
   export ADK_API_KEY="your-shared-adk-api-key"
   ```
2. Preview all `gcloud` commands with `--dry-run`:
   ```bash
   cd flask_frontend
   PROJECT_ID="your-gcp-project-id" \
   REGION="us-central1" \
   ADK_BASE_URL="https://sandow-os-adk-gwp7owlkoq-uc.a.run.app" \
   ./deploy_cloud_run.sh --dry-run --setup-apis --setup-secrets
   ```
3. Run the first-time deployment (provisions Secret Manager secrets, grants `roles/secretmanager.secretAccessor`, builds via Cloud Build, and deploys to Cloud Run):
   ```bash
   cd flask_frontend
   PROJECT_ID="your-gcp-project-id" \
   REGION="us-central1" \
   ADK_BASE_URL="https://sandow-os-adk-gwp7owlkoq-uc.a.run.app" \
   ./deploy_cloud_run.sh --setup-apis --setup-secrets
   ```
4. Copy the printed Cloud Run URL (e.g., `https://sandow-os-web-xxxx-uc.a.run.app`) and add:
   ```text
   https://sandow-os-web-xxxx-uc.a.run.app/auth/callback
   ```
   to **Authorized redirect URIs** in your Google Cloud OAuth 2.0 Web Client (Step 1).

### Option B: Manual Secret Manager & `gcloud run deploy` Commands

```bash
export PROJECT_ID="your-gcp-project-id"
export REGION="us-central1"
export SERVICE_NAME="sandow-os-web"
export IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/sandow-os/${SERVICE_NAME}:latest"

# 1. Create secrets (skip any secret that already exists, e.g. ADK_API_KEY)
for SECRET_NAME in FLASK_SECRET_KEY GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET ADK_API_KEY; do
  gcloud secrets create "${SECRET_NAME}" --replication-policy="automatic" --project="${PROJECT_ID}" --quiet
done

printf '%s' "$FLASK_SECRET_KEY"     | gcloud secrets versions add FLASK_SECRET_KEY     --data-file=- --project="${PROJECT_ID}" --quiet
printf '%s' "$GOOGLE_CLIENT_ID"     | gcloud secrets versions add GOOGLE_CLIENT_ID     --data-file=- --project="${PROJECT_ID}" --quiet
printf '%s' "$GOOGLE_CLIENT_SECRET" | gcloud secrets versions add GOOGLE_CLIENT_SECRET --data-file=- --project="${PROJECT_ID}" --quiet
printf '%s' "$ADK_API_KEY"          | gcloud secrets versions add ADK_API_KEY          --data-file=- --project="${PROJECT_ID}" --quiet

# 2. Build image
gcloud builds submit ./flask_frontend \
  --tag="${IMAGE_URI}" \
  --region="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet

# 3. Deploy to Cloud Run
gcloud run deploy "${SERVICE_NAME}" \
  --image="${IMAGE_URI}" \
  --region="${REGION}" \
  --project="${PROJECT_ID}" \
  --port=8080 \
  --cpu=1 \
  --memory=512Mi \
  --concurrency=40 \
  --timeout=120 \
  --allow-unauthenticated \
  --set-env-vars="^|^ENVIRONMENT=production|LOG_LEVEL=INFO|ADK_BASE_URL=https://sandow-os-adk-gwp7owlkoq-uc.a.run.app|ADK_TIMEOUT_SECONDS=90|USE_CLOUD_RUN_ID_TOKEN=false" \
  --set-secrets="FLASK_SECRET_KEY=FLASK_SECRET_KEY:latest,GOOGLE_CLIENT_ID=GOOGLE_CLIENT_ID:latest,GOOGLE_CLIENT_SECRET=GOOGLE_CLIENT_SECRET:latest,ADK_API_KEY=ADK_API_KEY:latest" \
  --quiet
```

> **Private IAM-Locked ADK Service**: If your ADK Cloud Run service does NOT allow unauthenticated ingress, set `USE_CLOUD_RUN_ID_TOKEN=true` and grant the Flask runtime service account `roles/run.invoker` on `sandow-os-adk`. `app/adk_client.py` will automatically fetch a Cloud Run OIDC ID token via `google.oauth2.id_token.fetch_id_token` and send it in `X-Serverless-Authorization` (or `Authorization` if `CLOUD_RUN_ID_TOKEN_HEADER=Authorization`).

---

## Step 3: Local Development & Testing

```bash
cd flask_frontend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest

# Run automated Flask frontend tests
.venv/bin/pytest -v

# Run locally (add http://localhost:8080/auth/callback to OAuth Client redirect URIs)
ENVIRONMENT=local \
FLASK_SECRET_KEY="dev-secret-key" \
GOOGLE_CLIENT_ID="your-client-id.apps.googleusercontent.com" \
GOOGLE_CLIENT_SECRET="your-client-secret" \
ADK_BASE_URL="https://sandow-os-adk-gwp7owlkoq-uc.a.run.app" \
ADK_API_KEY="your-shared-adk-api-key" \
.venv/bin/python -m app.main
```

Open `http://localhost:8080` in your browser and sign in with Google.

---

## API Routes Reference

| Method & Route | Auth | Purpose |
|---|---|---|
| `GET /health` | Public | Cloud Run health check |
| `GET /login`, `GET /login/google`, `GET /auth/callback` | Public | Google OAuth 2.0 SSO flow |
| `POST /logout` | Session | Clears encrypted session cookie |
| `GET /` | Session | Renders 4-page SandowOS SPA (`index.html`) |
| `GET /api/bootstrap` | Session | Auto-provisions `SandowOS_DB`, loads profile, plan, lifts, nutrition, snapshots & `next_intake_due` |
| `GET /api/connection-status` | Session | Checks Google Sheet + ADK `/health` connectivity |
| `POST /api/intake/chat` | Session | Proxies conversational intake to ADK `/v1/intake/chat` |
| `POST /api/intake/sandow-assess` | Session | Uploads optional photo to `SandowOS_Photos` + proxies to ADK `/v1/intake/sandow-assess` |
| `POST /api/plan/save` | Session | Saves `Profile` (+90d `next_intake_due`), `TrainingPlan`, and `BodyMeasurements` |
| `POST /api/lifts/log` | Session | Appends working set to `LiftLogs` + returns rolling 10d muscle heatmap |
| `GET /api/lifts/muscle-heatmap?days=10` | Session | Computes rolling N-day muscle effective set volume for SVG mannequin |
| `POST /api/nutrition/estimate` | Session | Proxies photo/text to ADK `/v1/nutrition/estimate` (preview before save) |
| `POST /api/nutrition/log` | Session | Saves confirmed meal to `NutritionLogs` + optional photo to `SandowOS_Photos` |
| `GET /api/nutrition/logs?date=YYYY-MM-DD` | Session | Loads meals & macro totals for selected calendar date |
| `PUT /api/nutrition/<entry_id>` | Session | Inline-updates meal entry in `NutritionLogs` |
| `DELETE /api/nutrition/<entry_id>` | Session | Deletes meal entry from `NutritionLogs` |
| `GET /api/analytics/data?range=30d` | Session | Loads historical lifts, nutrition, measurements & snapshots (`14d\|30d\|90d\|1y\|all`) |
| `POST /api/analytics/assess` | Session | Aggregates multi-horizon metrics -> ADK `/v1/analytics/assess` -> persists in `AnalyticsSnapshots` |
