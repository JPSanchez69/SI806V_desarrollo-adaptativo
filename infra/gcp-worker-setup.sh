#!/usr/bin/env bash
# Infraestructura del worker (outbox → Cloud Tasks → Cloud Run privado). Idempotente.
#
#   PROJECT_ID=adaptads-dev-514305 ./infra/gcp-worker-setup.sh pre    # antes del 1er deploy
#   PROJECT_ID=adaptads-dev-514305 ./infra/gcp-worker-setup.sh post   # después (worker existe)
set -euo pipefail

: "${PROJECT_ID:?Define PROJECT_ID}"
PHASE="${1:?Uso: $0 pre|post}"
REGION="${REGION:-southamerica-east1}"
QUEUE="adaptads-events"
WORKER="adaptads-worker"
RUNTIME_SA="adaptads-api@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "$PROJECT_ID" >/dev/null

if [[ "$PHASE" == "pre" ]]; then
  echo "==> Cola de Cloud Tasks ${QUEUE}"
  gcloud tasks queues describe "$QUEUE" --location "$REGION" >/dev/null 2>&1 ||
    gcloud tasks queues create "$QUEUE" --location "$REGION" \
      --max-attempts=5 --min-backoff=10s --max-backoff=300s --max-concurrent-dispatches=5

  echo "==> Permisos de la SA de runtime"
  # La API encola tareas...
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member "serviceAccount:${RUNTIME_SA}" --role roles/cloudtasks.enqueuer \
    --condition=None >/dev/null
  # ...firmadas con un token OIDC de sí misma (actAs sobre su propia SA).
  gcloud iam service-accounts add-iam-policy-binding "$RUNTIME_SA" \
    --member "serviceAccount:${RUNTIME_SA}" --role roles/iam.serviceAccountUser >/dev/null
  echo "OK fase pre"
  exit 0
fi

if [[ "$PHASE" == "post" ]]; then
  WORKER_URL=$(gcloud run services describe "$WORKER" --region "$REGION" --format='value(status.url)')
  echo "==> Worker: ${WORKER_URL}"

  echo "==> Solo la SA de runtime puede invocar el worker (Cloud Tasks y Scheduler la usan)"
  gcloud run services add-iam-policy-binding "$WORKER" --region "$REGION" \
    --member "serviceAccount:${RUNTIME_SA}" --role roles/run.invoker >/dev/null

  upsert_job() {
    local name="$1" schedule="$2" path="$3"
    local args=(--location "$REGION" --schedule "$schedule" --time-zone "America/Lima"
      --uri "${WORKER_URL}${path}" --http-method POST
      --oidc-service-account-email "$RUNTIME_SA" --oidc-token-audience "$WORKER_URL")
    if gcloud scheduler jobs describe "$name" --location "$REGION" >/dev/null 2>&1; then
      gcloud scheduler jobs update http "$name" "${args[@]}" >/dev/null
    else
      gcloud scheduler jobs create http "$name" "${args[@]}" >/dev/null
    fi
    echo "   job ${name}: ${schedule} → ${path}"
  }
  echo "==> Cloud Scheduler (capa gratuita: 3 jobs)"
  upsert_job adaptads-dispatch-pending "*/5 * * * *" /internal/cron/dispatch-pending
  upsert_job adaptads-keepalive "0 8 * * *" /internal/cron/keepalive
  upsert_job adaptads-sync-insights "20 * * * *" /internal/cron/sync-insights
  echo "OK fase post"
  exit 0
fi

echo "Fase desconocida: $PHASE" >&2
exit 1
