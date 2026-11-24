#!/usr/bin/env bash
# Despliega el Worker con la API de Cloudflare (sin instalar wrangler).
# Requiere: CF_ACCOUNT_ID y el secreto cloudflare-workers-token en Secret Manager.
set -euo pipefail
cd "$(dirname "$0")"
: "${CF_ACCOUNT_ID:?define CF_ACCOUNT_ID}"
PROJECT="${GCP_PROJECT:-adaptads-dev-514305}"
TOKEN=$(gcloud secrets versions access latest --secret cloudflare-workers-token --project "$PROJECT" | tr -d '[:space:]')
API="https://api.cloudflare.com/client/v4/accounts/${CF_ACCOUNT_ID}/workers/scripts/adaptads-landings"
META='{"main_module":"index.js","compatibility_date":"2026-11-01","bindings":[{"type":"r2_bucket","name":"BUCKET","bucket_name":"adaptads-landings"}]}'
curl -fsS -X PUT "$API" -H "Authorization: Bearer $TOKEN" \
  -F "metadata=${META};type=application/json" \
  -F "index.js=@index.js;type=application/javascript+module" | python -c "import sys,json;d=json.load(sys.stdin);print('deploy:',d.get('success'),d.get('errors'))"
curl -fsS -X POST "$API/subdomain" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  --data '{"enabled":true,"previews_enabled":false}' | python -c "import sys,json;d=json.load(sys.stdin);print('workers.dev:',d.get('success'),d.get('errors'))"
