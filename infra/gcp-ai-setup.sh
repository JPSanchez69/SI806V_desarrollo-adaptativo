#!/usr/bin/env bash
# Habilita Vertex AI (Gemini) para el asistente de propuestas. Idempotente.
#
#   PROJECT_ID=adaptads-dev-514305 ./infra/gcp-ai-setup.sh
set -euo pipefail

: "${PROJECT_ID:?Define PROJECT_ID}"
RUNTIME_SA="adaptads-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> Habilitando Vertex AI"
gcloud services enable aiplatform.googleapis.com

echo "==> La SA de runtime (Cloud Run) puede invocar modelos de Vertex AI"
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member "serviceAccount:${RUNTIME_SA}" --role roles/aiplatform.user \
  --condition=None >/dev/null

echo "OK. El modelo y la región se configuran en el backend (VERTEX_MODEL, VERTEX_LOCATION)."
