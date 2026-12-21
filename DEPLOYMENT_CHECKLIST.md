# SandowOS — Production Deployment Checklist & Security Audit

Use this checklist to deploy both the **Python 3.12 ADK FastAPI backend** (Google Cloud Run + Secret Manager) and the **Google Apps Script Web App frontend** (`clasp`), audit security controls, and execute end-to-end verification tests.

---

## 1. Backend Deployment — Google Cloud Run (`adk_backend`)

### Prerequisites
- [ ] Google Cloud project created with billing enabled (`PROJECT_ID`).
- [ ] Authenticated locally with `gcloud auth login` and verified active account.
- [ ] `GEMINI_API_KEY` obtained from Google AI Studio (or Vertex AI configured if setting `GOOGLE_GENAI_USE_VERTEXAI=TRUE`).
- [ ] High-entropy random `ADK_API_KEY` generated (e.g., `openssl rand -hex 32`) for Apps Script HMAC-SHA256 signing (`X-App-Signature`).
- [ ] High-entropy random `LOG_HASH_SALT` generated (e.g., `openssl rand -hex 24`) so user email hashes are salted consistently.

### Preview & Deploy via `deploy_cloud_run.sh`
1. **Dry-run first** to review every command and flag before mutating GCP resources:
   ```bash
   cd adk_backend
   PROJECT_ID="your-gcp-project-id" \
   REGION="us-central1" \
   AUTH_MODE="either" \
   GOOGLE_OAUTH_CLIENT_IDS="your-apps-script-client-id.apps.googleusercontent.com" \
   ./deploy_cloud_run.sh --dry-run
   ```
2. **First-time deployment** (enables APIs, provisions `GEMINI_API_KEY` and `ADK_API_KEY` in Secret Manager, grants `roles/secretmanager.secretAccessor` to the Cloud Run runtime service account, builds the container via Cloud Build, and deploys to Cloud Run):
   ```bash
   cd adk_backend
   PROJECT_ID="your-gcp-project-id" \
   REGION="us-central1" \
   AUTH_MODE="either" \
   GOOGLE_OAUTH_CLIENT_IDS="your-apps-script-client-id.apps.googleusercontent.com" \
   ./deploy_cloud_run.sh --setup-apis --setup-secrets
   ```
   > **Note on Secret Bindings**: `deploy_cloud_run.sh` binds `GEMINI_API_KEY` (to both `GEMINI_API_KEY` and `GOOGLE_API_KEY` for ADK/GenAI SDK compatibility) and `ADK_API_KEY` (to both `ADK_API_KEY` and `APP_SHARED_SECRET` in `app/auth.py`). If `LOG_HASH_SALT` exists in Secret Manager, it is automatically bound as well.
3. **Subsequent code-only redeploys** (reuses existing APIs and secrets):
   ```bash
   cd adk_backend
   PROJECT_ID="your-gcp-project-id" ./deploy_cloud_run.sh
   ```
4. **Verify Backend Health & End-to-End Pydantic Contracts**:
   ```bash
   cd adk_backend
   .venv/bin/python verify_backend.py \
     --base-url "https://sandow-os-adk-xxxx-uc.a.run.app" \
     --api-key "$ADK_API_KEY"
   ```
   - [ ] `/health` returns `200 OK` with expected `fast_multimodal` and `deep_analytics` models.
   - [ ] `/v1/intake/chat`, `/v1/intake/sandow-assess`, `/v1/nutrition/estimate`, and `/v1/analytics/assess` all return `200 OK`, echo `X-Correlation-ID`, and pass strict Pydantic v2 validation.

---

## 2. Frontend Deployment — Google Apps Script (`apps_script`) via `clasp`

### Step A: Install & Authenticate `clasp`
- [ ] Enable the Google Apps Script API at [script.google.com/home/usersettings](https://script.google.com/home/usersettings).
- [ ] Install and log in to `clasp`:
  ```bash
  npm install -g @google/clasp
  clasp login
  ```

### Step B: Configure `.clasp.json`
- [ ] Copy the example manifest (never commit `.clasp.json` — it is excluded in `.gitignore`):
  ```bash
  cd apps_script
  cp .clasp.json.example .clasp.json
  ```
- [ ] Create a standalone Apps Script project (or copy your existing Script ID from **Project Settings -> IDs -> Script ID**):
  ```bash
  # Optional: create a new standalone project directly
  clasp create --type standalone --title "SandowOS" --rootDir .
  ```
- [ ] Edit `apps_script/.clasp.json` to set your real `"scriptId"` and `"projectId"` (matching your GCP project).

### Step C: Push Source Files & Link GCP Project
- [ ] Push all `.gs`, `.html`, and `appsscript.json` files:
  ```bash
  cd apps_script
  clasp push
  ```
- [ ] Open the Apps Script IDE (`clasp open`) and go to **Project Settings -> Google Cloud Platform (GCP) Project -> Change project**:
  - Enter your GCP **Project Number** (required so `ScriptApp.getIdentityToken()` mints Google OIDC ID tokens matching `GOOGLE_OAUTH_CLIENT_IDS`).
  - Configure the OAuth Consent Screen in GCP Console (External or Internal) with the least-privilege scopes declared in `apps_script/appsscript.json`:
    - `openid`
    - `https://www.googleapis.com/auth/drive.file`
    - `https://www.googleapis.com/auth/spreadsheets`
    - `https://www.googleapis.com/auth/script.external_request`
    - `https://www.googleapis.com/auth/userinfo.email`
    - `https://www.googleapis.com/auth/userinfo.profile`

### Step D: Configure Apps Script Script Properties (Never Hardcode!)
In the Apps Script IDE, navigate to **Project Settings -> Script Properties -> Add script property**:
- [ ] `ADK_BASE_URL` = `https://sandow-os-adk-xxxx-uc.a.run.app` (exact Cloud Run URL, no trailing slash)
- [ ] `ADK_API_KEY` = exact shared secret stored in Secret Manager `ADK_API_KEY`
- [ ] `LOG_HASH_SALT` = exact salt stored in Secret Manager `LOG_HASH_SALT` (keeps `user_hash` identical across Apps Script and Cloud Run logs)
- [ ] *(Optional)* `ADK_MAX_PAYLOAD_BYTES` = `6291456` (6 MB ceiling)

### Step E: Publish as a Web App
In the Apps Script IDE, click **Deploy -> New deployment**:
1. Click the gear icon next to *Select type* and choose **Web app**.
2. Set **Description** (e.g., `v1.0.0 — Initial SandowOS production release`).
3. Set **Execute as**: **`User accessing the web app`** (`USER_ACCESSING` — mandatory so each user's `SandowOS_DB` Sheet and `SandowOS_Photos` folder are created inside **their own** Google Drive).
4. Set **Who has access**: **`Anyone with Google account`** (or `Anyone within <Your Organization>` for private Google Workspace rollouts).
5. Click **Deploy**, authorize permissions on first run, and copy the Web App URL (`https://script.google.com/macros/s/.../exec`).

*(Alternatively, after updating code via `clasp push`, deploy a new version from CLI with `clasp deploy --description "v1.0.x"` and verify the deployment settings in the Apps Script Deployments dialog.)*

### Step F: First-Login Frontend Smoke Check
- [ ] Open the Web App URL in an incognito browser signed into a test Google account.
- [ ] Confirm OAuth consent prompts only for the 6 scopes in `appsscript.json`.
- [ ] Verify auto-provisioning creates `SandowOS Fitness Data/SandowOS_DB` (all 7 tabs with styled frozen headers) and `SandowOS Fitness Data/SandowOS_Photos` in the test user's Google Drive.
- [ ] Verify the sidebar status pill shows **Drive & AI Connected** (green dot + latency).
- [ ] Test all 4 pages: **Intake** (chat + Sandow photo/ratios), **Track Lifts** (log set + rest timer + 10-day mannequin), **Nutrition** (photo/text estimate -> editable preview -> save/edit/delete), and **Analytics** (4 charts + time-range filter + AI Progress Assessment saved to `AnalyticsSnapshots`).

---

## 3. Security Audit Checklist

Run this audit before every production release.

### A. No API Keys Hardcoded in Apps Script HTML/JS or Git
- [ ] **Runtime Secret Loading**: Verify `apps_script/AdkClient.gs` loads `ADK_BASE_URL` and `ADK_API_KEY` solely from `PropertiesService.getScriptProperties()`.
- [ ] **Git Hygiene**: Verify `.gitignore` excludes `.env`, `.env.*` (except `.env.example`), `.clasp.json`, `.clasprc.json`, `*.pem`, `*.key`, and `service-account*.json`.
- [ ] **Zero Secrets in Frontend HTML/JS**: Verify `apps_script/*.html` contains zero API keys, client secrets, or bearer tokens.
- [ ] **Automated Pre-Deploy Scan**:
  ```bash
  grep -rnE "AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9]{20,}|ya29\.[0-9A-Za-z_-]+|BEGIN (RSA |EC )?PRIVATE KEY" \
    apps_script/ adk_backend/app/ adk_backend/tests/ || echo "PASS: No hardcoded secrets found"
  ```

### B. Client-Side Image Compression & User-Owned Google Drive Storage Only
- [ ] **Client-Side Canvas Compression**: Verify every `<input type="file">` in `PageIntake.html` (`visionPhotoInput`) and `PageNutrition.html` (`nutritionPhotoInput`, `nutritionGalleryInput`) passes selected files through `resizeImageToBase64(file, 1024, 0.8)` (max 1024px JPEG on HTML5 canvas) before calling any RPC.
- [ ] **Private Per-User Drive Storage**: Verify `SheetRepo.savePhotoToDrive()` writes images exclusively to `"SandowOS Fitness Data/SandowOS_Photos"` inside the accessing user's own Google Drive (`executeAs: USER_ACCESSING` + `drive.file` scope).
- [ ] **No Base64 in Sheets or Central DB**: Verify `BodyMeasurements.photo_drive_file_id` and `NutritionLogs.raw_ai_json.photo_drive_file_id` store **only** the Google Drive file ID — never base64 strings or data URIs.
- [ ] **Outbound Size Guard**: Verify `AdkClient.gs` rejects payloads above `ADK_MAX_PAYLOAD_BYTES` (default 6 MB) before `UrlFetchApp.fetch()`.

### C. Central Logging Privacy & Redaction (No Raw Images, Tokens, or Unhashed Emails)
- [ ] **Apps Script Redaction**: Verify `apps_script/Logger.gs` (`SandowLogger.redactString` & `sanitizeValue`) redacts `data:image/...;base64,...`, long base64 payloads (`>=200` chars), JWTs (`eyJ...`), `Bearer` tokens, sensitive key names (`token`, `authorization`, `signature`, `secret`, `api_key`, `image`, `photo`, `base64`), and replaces raw email addresses with salted 16-char SHA-256 hashes (`[EMAIL_HASH:...]`).
- [ ] **Backend Cloud Logging Redaction**: Verify `adk_backend/app/logging_utils.py` enforces identical redaction across messages, metadata, and exception tracebacks, and that `RequestValidationError` in `app/main.py` strips raw `input` values.
- [ ] **Analytics PII Stripping**: Verify `Code.gs` omits `email` from `profile_context` before invoking `/v1/analytics/assess`.
- [ ] **Automated Redaction Verification**:
  ```bash
  cd adk_backend && .venv/bin/pytest -v tests/test_logging_utils.py
  ```

### D. Friendly UI Toasts & Clean Correlation ID Logging on Every `google.script.run` Error
- [ ] **Server-Side Correlation Tagging**: Verify every RPC handler in `apps_script/Code.gs` creates a `cid = SandowLogger.newCorrelationId()`, logs `ERROR` via `logEvent(...)` with `cid`, and re-throws via `wrapRpcError_(err, cid)` (which redacts sensitive strings and appends `[cid=<uuid>]`).
- [ ] **Client-Side Failure Logging**: Verify `rpc(fnName, arg)` in `apps_script/App.html` extracts `correlationId`, logs a clean structured error payload to `console.error`, and rejects with `friendlyMessage` + `correlationId`.
- [ ] **Complete Toast Coverage**: Verify every `rpc(...)` call site in `App.html` (`bootstrapApp`, `checkConnectionStatus`, `intakeChatTurn`, `approveAndSaveIntakePlan`, `analyzePhysiquePhoto`, `logLiftSet`, `estimateMealMacros`, `saveNutritionEntry`, `getNutritionLogsByDate`, `updateNutritionEntry`, `deleteNutritionEntry`, `getAnalyticsDataset`, `generateAnalyticsAssessment`) catches errors and invokes `showToast(..., 'error')`, displaying clean user-facing text plus a monospace `Ref ID: <correlation_id>` line.

---

## 4. End-to-End Verification Suite

### Offline / CI Verification (No Live Gemini Quota Required)
```bash
cd adk_backend
.venv/bin/pytest -v
.venv/bin/python verify_backend.py --in-process-mock
```

### Live Cloud Run Smoke Verification
```bash
cd adk_backend
# Using HMAC-signed ADK_API_KEY (recommended for backend smoke testing)
.venv/bin/python verify_backend.py \
  --base-url "https://sandow-os-adk-xxxx-uc.a.run.app" \
  --api-key "$ADK_API_KEY"

# Or using a Google OIDC ID Token
.venv/bin/python verify_backend.py \
  --base-url "https://sandow-os-adk-xxxx-uc.a.run.app" \
  --id-token "$GOOGLE_ID_TOKEN"
```
