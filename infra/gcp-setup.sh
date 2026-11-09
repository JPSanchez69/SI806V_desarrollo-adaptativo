#!/usr/bin/env bash
# Aprovisiona GCP para AdaptAds (una sola vez). Idempotente en lo posible.
#
# Uso:
#   PROJECT_ID=mi-proyecto ./infra/gcp-setup.sh
#
# Requisitos: gcloud autenticado (`gcloud auth login`) con permisos de Owner
# sobre el proyecto y facturación vinculada.
set -euo pipefail

: "${PROJECT_ID:?Define PROJECT_ID}"
REGION="${REGION:-southamerica-east1}"
GITHUB_REPO="${GITHUB_REPO:-JPSanchez69/SI806V_desarrollo-adaptativo}"
AR_REPO="adaptads"
POOL="github"
PROVIDER="github-oidc"
DEPLOYER_SA="gh-deployer@${PROJECT_ID}.iam.gserviceaccount.com"
RUNTIME_SA="adaptads-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "$PROJECT_ID"
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')

echo "==> Habilitando APIs"
gcloud services enable \
  run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com \
  iamcredentials.googleapis.com sts.googleapis.com \
  cloudtasks.googleapis.com cloudscheduler.googleapis.com

echo "==> Artifact Registry"
gcloud artifacts repositories describe "$AR_REPO" --location "$REGION" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$AR_REPO" --repository-format docker --location "$REGION" \
    --description "Imágenes de AdaptAds"

echo "==> Cuentas de servicio"
gcloud iam service-accounts describe "$DEPLOYER_SA" >/dev/null 2>&1 ||
  gcloud iam service-accounts create gh-deployer --display-name "GitHub Actions deployer"
gcloud iam service-accounts describe "$RUNTIME_SA" >/dev/null 2>&1 ||
  gcloud iam service-accounts create adaptads-api --display-name "AdaptAds runtime (Cloud Run)"

for role in roles/run.admin roles/artifactregistry.writer; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member "serviceAccount:${DEPLOYER_SA}" --role "$role" --condition=None >/dev/null
done
# El deployer puede desplegar servicios que corren como la SA de runtime.
gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
  --member "serviceAccount:${DEPLOYER_SA}" --role roles/iam.serviceAccountUser >/dev/null
# La SA de runtime lee secretos (DATABASE_URL, más adelante claves de Meta/R2).
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member "serviceAccount:${RUNTIME_SA}" --role roles/secretmanager.secretAccessor \
  --condition=None >/dev/null

echo "==> Workload Identity Federation (GitHub OIDC, sin llaves JSON)"
gcloud iam workload-identity-pools describe "$POOL" --location global >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools create "$POOL" --location global --display-name "GitHub"
gcloud iam workload-identity-pools providers describe "$PROVIDER" \
  --location global --workload-identity-pool "$POOL" >/dev/null 2>&1 ||
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
    --location global --workload-identity-pool "$POOL" \
    --issuer-uri "https://token.actions.githubusercontent.com" \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition "assertion.repository == '${GITHUB_REPO}'"

gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER_SA" \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${GITHUB_REPO}" \
  >/dev/null

echo "==> Secreto database-url"
if ! gcloud secrets describe database-url >/dev/null 2>&1; then
  echo "Pega el connection string del Transaction pooler (postgresql+asyncpg://...:6543/postgres) y Enter:"
  read -rs DB_URL
  printf '%s' "$DB_URL" | gcloud secrets create database-url --data-file=- --replication-policy automatic
fi

WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"

cat <<EOF

==> Listo. Configura estas *variables* (no secretos) en GitHub:
    Settings > Secrets and variables > Actions > Variables

  GCP_PROJECT_ID   = ${PROJECT_ID}
  GCP_REGION       = ${REGION}
  GCP_WIF_PROVIDER = ${WIF_PROVIDER}
  GCP_DEPLOYER_SA  = ${DEPLOYER_SA}
  GCP_RUNTIME_SA   = ${RUNTIME_SA}
  SUPABASE_URL     = https://hqfqojhkmycildczivow.supabase.co

O con gh:
  gh variable set GCP_PROJECT_ID   -b "${PROJECT_ID}"
  gh variable set GCP_REGION       -b "${REGION}"
  gh variable set GCP_WIF_PROVIDER -b "${WIF_PROVIDER}"
  gh variable set GCP_DEPLOYER_SA  -b "${DEPLOYER_SA}"
  gh variable set GCP_RUNTIME_SA   -b "${RUNTIME_SA}"
  gh variable set SUPABASE_URL     -b "https://hqfqojhkmycildczivow.supabase.co"

Recomendado: crea una alerta de presupuesto de S/ 50 en
  Billing > Budgets & alerts (o: gcloud billing budgets create ...).
EOF
