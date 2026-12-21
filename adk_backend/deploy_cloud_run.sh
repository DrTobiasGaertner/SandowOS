#!/usr/bin/env bash
# ==============================================================================
# SandowOS ADK FastAPI Backend — Google Cloud Run Build & Deploy Script
# ==============================================================================
# Builds the Python 3.12 ADK container via Cloud Build, pushes to Artifact
# Registry, and deploys to Google Cloud Run with Secret Manager bindings for
# `GEMINI_API_KEY` and `ADK_API_KEY` (and optional `LOG_HASH_SALT`).
#
# Usage:
#   PROJECT_ID=my-gcp-project ./deploy_cloud_run.sh
#   PROJECT_ID=my-gcp-project ./deploy_cloud_run.sh --dry-run
#   PROJECT_ID=my-gcp-project ./deploy_cloud_run.sh --setup-apis --setup-secrets
#
# Optional Environment Variables:
#   PROJECT_ID                GCP project ID (required; or active gcloud project)
#   REGION                    Cloud Run / Artifact Registry region (default: us-central1)
#   SERVICE_NAME              Cloud Run service name (default: sandow-os-adk)
#   AR_REPO                   Artifact Registry Docker repo (default: sandow-os)
#   IMAGE_TAG                 Docker image tag (default: UTC YYYYMMDD-HHMMSS)
#   AUTH_MODE                 google_id_token | app_signature | either (default: either)
#   GOOGLE_OAUTH_CLIENT_IDS   Comma-separated OAuth 2.0 Client IDs for OIDC verification
#   GEMINI_MODEL              Fast multimodal Gemini model (default: gemini-3.5-flash)
#   GEMINI_ANALYTICS_MODEL    Deep analytics Gemini model (default: gemini-3.5-pro)
#   ALLOWED_ORIGINS           Comma-separated CORS origins
#   RUNTIME_SERVICE_ACCOUNT   Optional dedicated Cloud Run service account email
#   GEMINI_API_KEY_SECRET     Secret Manager name for Gemini API key (default: GEMINI_API_KEY)
#   ADK_API_KEY_SECRET        Secret Manager name for shared ADK API key (default: ADK_API_KEY)
#   LOG_HASH_SALT_SECRET      Optional Secret Manager name for log salt (default: LOG_HASH_SALT)
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

DRY_RUN=false
SETUP_APIS=false
SETUP_SECRETS=false

usage() {
  sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'
}

for arg in "$@"; do
  case "$arg" in
    --dry-run)
      DRY_RUN=true
      ;;
    --setup-apis)
      SETUP_APIS=true
      ;;
    --setup-secrets)
      SETUP_SECRETS=true
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $arg" >&2
      usage
      exit 1
      ;;
  esac
done

if ! command -v gcloud >/dev/null 2>&1; then
  echo "ERROR: gcloud CLI is not installed or not in PATH." >&2
  exit 1
fi

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "ERROR: PROJECT_ID is required. Example: PROJECT_ID=my-gcp-project ./deploy_cloud_run.sh" >&2
  exit 1
fi

REGION="${REGION:-us-central1}"
SERVICE_NAME="${SERVICE_NAME:-sandow-os-adk}"
AR_REPO="${AR_REPO:-sandow-os}"
IMAGE_TAG="${IMAGE_TAG:-$(date -u +%Y%m%d-%H%M%S)}"

AUTH_MODE="${AUTH_MODE:-either}"
GOOGLE_OAUTH_CLIENT_IDS="${GOOGLE_OAUTH_CLIENT_IDS:-}"
GEMINI_MODEL="${GEMINI_MODEL:-gemini-3.5-flash}"
GEMINI_ANALYTICS_MODEL="${GEMINI_ANALYTICS_MODEL:-gemini-3.5-pro}"
ALLOWED_ORIGINS="${ALLOWED_ORIGINS:-https://script.google.com,https://script.googleusercontent.com}"
RUNTIME_SERVICE_ACCOUNT="${RUNTIME_SERVICE_ACCOUNT:-}"

GEMINI_API_KEY_SECRET="${GEMINI_API_KEY_SECRET:-GEMINI_API_KEY}"
ADK_API_KEY_SECRET="${ADK_API_KEY_SECRET:-ADK_API_KEY}"
LOG_HASH_SALT_SECRET="${LOG_HASH_SALT_SECRET:-LOG_HASH_SALT}"

IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/${SERVICE_NAME}:${IMAGE_TAG}"

run_cmd() {
  echo "+ $*"
  if [[ "${DRY_RUN}" == "false" ]]; then
    "$@"
  fi
}

echo "=============================================================================="
echo "SandowOS ADK Cloud Run Deployment"
echo "  Project:      ${PROJECT_ID}"
echo "  Region:       ${REGION}"
echo "  Service:      ${SERVICE_NAME}"
echo "  Image:        ${IMAGE_URI}"
echo "  Auth Mode:    ${AUTH_MODE}"
echo "  Dry Run:      ${DRY_RUN}"
echo "=============================================================================="

# ------------------------------------------------------------------------------
# Step 1 (Opt-In): Enable Required Google Cloud APIs
# ------------------------------------------------------------------------------
if [[ "${SETUP_APIS}" == "true" ]]; then
  echo ""
  echo "[1/5] Enabling required Google Cloud APIs..."
  run_cmd gcloud services enable \
    run.googleapis.com \
    cloudbuild.googleapis.com \
    artifactregistry.googleapis.com \
    secretmanager.googleapis.com \
    --project="${PROJECT_ID}" \
    --quiet
else
  echo ""
  echo "[1/5] Skipping API enablement (pass --setup-apis to enable Run/Build/AR/Secret Manager APIs)."
fi

# ------------------------------------------------------------------------------
# Step 2: Ensure Artifact Registry Docker Repository Exists
# ------------------------------------------------------------------------------
echo ""
echo "[2/5] Checking Artifact Registry repository '${AR_REPO}' in ${REGION}..."
if [[ "${DRY_RUN}" == "true" ]]; then
  echo "+ gcloud artifacts repositories describe ${AR_REPO} --location=${REGION} --project=${PROJECT_ID} || gcloud artifacts repositories create ${AR_REPO} --location=${REGION} --repository-format=docker --project=${PROJECT_ID} --quiet"
else
  if ! gcloud artifacts repositories describe "${AR_REPO}" \
    --location="${REGION}" \
    --project="${PROJECT_ID}" \
    --format="value(name)" >/dev/null 2>&1; then
    run_cmd gcloud artifacts repositories create "${AR_REPO}" \
      --location="${REGION}" \
      --repository-format=docker \
      --description="SandowOS ADK backend container images" \
      --project="${PROJECT_ID}" \
      --quiet
  else
    echo "  Artifact Registry repository '${AR_REPO}' already exists."
  fi
fi

# ------------------------------------------------------------------------------
# Step 3 (Opt-In): Create/Update Secret Manager Secrets & Bind Runtime Access
# ------------------------------------------------------------------------------
ensure_secret() {
  local secret_name="$1"
  local env_var_name="$2"
  local prompt_label="$3"

  if [[ "${DRY_RUN}" == "true" ]]; then
    echo "+ [secret] Ensure ${secret_name} exists and add version from ${env_var_name}"
    return 0
  fi

  if ! gcloud secrets describe "${secret_name}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    gcloud secrets create "${secret_name}" \
      --replication-policy="automatic" \
      --project="${PROJECT_ID}" \
      --quiet
  fi

  local secret_val="${!env_var_name:-}"
  if [[ -z "${secret_val}" ]]; then
    read -r -s -p "Enter value for ${prompt_label} (${secret_name}): " secret_val
    echo ""
  fi
  if [[ -z "${secret_val}" ]]; then
    echo "ERROR: Empty value provided for secret '${secret_name}'." >&2
    exit 1
  fi

  printf '%s' "${secret_val}" | gcloud secrets versions add "${secret_name}" \
    --data-file=- \
    --project="${PROJECT_ID}" \
    --quiet
  unset secret_val
}

if [[ "${SETUP_SECRETS}" == "true" ]]; then
  echo ""
  echo "[3/5] Provisioning Secret Manager secrets & granting runtime secretAccessor..."
  ensure_secret "${GEMINI_API_KEY_SECRET}" "GEMINI_API_KEY" "Gemini API Key"
  ensure_secret "${ADK_API_KEY_SECRET}" "ADK_API_KEY" "SandowOS Shared ADK API Key"

  if [[ -n "${RUNTIME_SERVICE_ACCOUNT}" ]]; then
    TARGET_SA="${RUNTIME_SERVICE_ACCOUNT}"
  elif [[ "${DRY_RUN}" == "true" ]]; then
    TARGET_SA="<PROJECT_NUMBER>-compute@developer.gserviceaccount.com"
  else
    PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"
    TARGET_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
  fi

  for sec in "${GEMINI_API_KEY_SECRET}" "${ADK_API_KEY_SECRET}"; do
    run_cmd gcloud secrets add-iam-policy-binding "${sec}" \
      --member="serviceAccount:${TARGET_SA}" \
      --role="roles/secretmanager.secretAccessor" \
      --project="${PROJECT_ID}" \
      --quiet
  done

  if [[ -n "${LOG_HASH_SALT:-}" ]]; then
    ensure_secret "${LOG_HASH_SALT_SECRET}" "LOG_HASH_SALT" "Log Hash Salt"
    run_cmd gcloud secrets add-iam-policy-binding "${LOG_HASH_SALT_SECRET}" \
      --member="serviceAccount:${TARGET_SA}" \
      --role="roles/secretmanager.secretAccessor" \
      --project="${PROJECT_ID}" \
      --quiet
  fi
else
  echo ""
  echo "[3/5] Verifying Secret Manager secrets '${GEMINI_API_KEY_SECRET}' and '${ADK_API_KEY_SECRET}'..."
  if [[ "${DRY_RUN}" == "false" ]]; then
    for sec in "${GEMINI_API_KEY_SECRET}" "${ADK_API_KEY_SECRET}"; do
      if ! gcloud secrets describe "${sec}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
        echo "ERROR: Secret '${sec}' does not exist in project '${PROJECT_ID}'." >&2
        echo "       Re-run with --setup-secrets or create it manually via 'gcloud secrets create ${sec}'." >&2
        exit 1
      fi
    done
    echo "  Verified secrets exist in Secret Manager."
  else
    echo "+ gcloud secrets describe ${GEMINI_API_KEY_SECRET} --project=${PROJECT_ID}"
    echo "+ gcloud secrets describe ${ADK_API_KEY_SECRET} --project=${PROJECT_ID}"
  fi
fi

# ------------------------------------------------------------------------------
# Step 4: Build & Push Container Image via Cloud Build
# ------------------------------------------------------------------------------
echo ""
echo "[4/5] Building container image via Cloud Build..."
run_cmd gcloud builds submit "${SCRIPT_DIR}" \
  --tag="${IMAGE_URI}" \
  --region="${REGION}" \
  --project="${PROJECT_ID}" \
  --quiet

# ------------------------------------------------------------------------------
# Step 5: Deploy to Google Cloud Run with Secret Manager Bindings
# ------------------------------------------------------------------------------
echo ""
echo "[5/5] Deploying '${SERVICE_NAME}' to Cloud Run (${REGION})..."

# Use ^|^ custom delimiter so commas inside ALLOWED_ORIGINS / GOOGLE_OAUTH_CLIENT_IDS parse safely.
ENV_VARS="^|^ENVIRONMENT=production"
ENV_VARS+="|LOG_LEVEL=INFO"
ENV_VARS+="|REQUEST_TIMEOUT_SECONDS=60"
ENV_VARS+="|GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"
ENV_VARS+="|GOOGLE_CLOUD_LOCATION=${REGION}"
ENV_VARS+="|GOOGLE_GENAI_USE_VERTEXAI=FALSE"
ENV_VARS+="|GEMINI_MODEL=${GEMINI_MODEL}"
ENV_VARS+="|GEMINI_ANALYTICS_MODEL=${GEMINI_ANALYTICS_MODEL}"
ENV_VARS+="|SESSION_BACKEND=memory"
ENV_VARS+="|AUTH_MODE=${AUTH_MODE}"
ENV_VARS+="|ALLOWED_ORIGINS=${ALLOWED_ORIGINS}"
if [[ -n "${GOOGLE_OAUTH_CLIENT_IDS}" ]]; then
  ENV_VARS+="|GOOGLE_OAUTH_CLIENT_IDS=${GOOGLE_OAUTH_CLIENT_IDS}"
fi

# Bind GEMINI_API_KEY (+ GOOGLE_API_KEY for google-genai/ADK SDKs) and ADK_API_KEY (+ APP_SHARED_SECRET)
SECRETS_BINDING="GEMINI_API_KEY=${GEMINI_API_KEY_SECRET}:latest"
SECRETS_BINDING+=",GOOGLE_API_KEY=${GEMINI_API_KEY_SECRET}:latest"
SECRETS_BINDING+=",ADK_API_KEY=${ADK_API_KEY_SECRET}:latest"
SECRETS_BINDING+=",APP_SHARED_SECRET=${ADK_API_KEY_SECRET}:latest"

if [[ "${DRY_RUN}" == "false" ]] && gcloud secrets describe "${LOG_HASH_SALT_SECRET}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  SECRETS_BINDING+=",LOG_HASH_SALT=${LOG_HASH_SALT_SECRET}:latest"
fi

DEPLOY_ARGS=(
  gcloud run deploy "${SERVICE_NAME}"
  --image="${IMAGE_URI}"
  --region="${REGION}"
  --project="${PROJECT_ID}"
  --port=8080
  --cpu=1
  --memory=1Gi
  --concurrency=20
  --min-instances=0
  --max-instances=10
  --timeout=120
  --ingress=all
  --allow-unauthenticated
  --set-env-vars="${ENV_VARS}"
  --set-secrets="${SECRETS_BINDING}"
  --quiet
)

if [[ -n "${RUNTIME_SERVICE_ACCOUNT}" ]]; then
  DEPLOY_ARGS+=(--service-account="${RUNTIME_SERVICE_ACCOUNT}")
fi

run_cmd "${DEPLOY_ARGS[@]}"

if [[ "${DRY_RUN}" == "false" ]]; then
  SERVICE_URL="$(gcloud run services describe "${SERVICE_NAME}" \
    --region="${REGION}" \
    --project="${PROJECT_ID}" \
    --format="value(status.url)")"
  echo ""
  echo "=============================================================================="
  echo "Deployment complete!"
  echo "  Cloud Run URL: ${SERVICE_URL}"
  echo ""
  echo "Next steps:"
  echo "  1. Verify backend endpoints:"
  echo "     python3 ${SCRIPT_DIR}/verify_backend.py --base-url \"${SERVICE_URL}\" --api-key \"\$ADK_API_KEY\""
  echo "  2. Set Apps Script Script Properties:"
  echo "     ADK_BASE_URL = ${SERVICE_URL}"
  echo "     ADK_API_KEY  = <value stored in Secret Manager '${ADK_API_KEY_SECRET}'>"
  echo "=============================================================================="
else
  echo ""
  echo "Dry-run completed. Re-run without --dry-run to execute."
fi
