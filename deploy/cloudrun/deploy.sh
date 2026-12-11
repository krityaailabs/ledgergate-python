#!/usr/bin/env bash
# Section 10.4: LedgerGate and a lab Keycloak on Google Cloud Run. Owner-action: needs a Google Cloud project
# with billing switched on (free tier). One copy (--max-instances 1, D-10.1). Teardown: deploy/cloudrun/teardown.sh
# usage: IMAGE=ghcr.io/...@sha256:... KEYCLOAK_IMAGE=ghcr.io/...@sha256:... PROJECT=... bash deploy/cloudrun/deploy.sh [--yes]
set -u
. "$(dirname "$0")/../common.sh"
need IMAGE; need KEYCLOAK_IMAGE; need PROJECT
REGION=${REGION:-us-central1}
if [ "$YES" = 1 ]; then
  NUMBER=${PROJECT_NUMBER:-$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')} || exit 1
  [ -n "$NUMBER" ] || { echo "no project number for $PROJECT" >&2; exit 1; }
else
  NUMBER=${PROJECT_NUMBER:-PROJECT_NUMBER}
fi
# Cloud Run's address for a service: https://<service>-<project number>.<region>.run.app
KC_URL=https://ledgergate-keycloak-$NUMBER.$REGION.run.app
LG_URL=https://ledgergate-$NUMBER.$REGION.run.app

run gcloud config set project "$PROJECT"
run gcloud services enable run.googleapis.com secretmanager.googleapis.com
# The request-state key: generated here, stored in Secret Manager, never typed, never an environment variable.
if [ "$YES" = 1 ]; then
  python -c "import secrets; print(secrets.token_urlsafe(48), end='')" \
    | gcloud secrets create ledgergate-request-state --data-file=- || exit 1
else
  echo "+ python -c \"import secrets; ...\" | gcloud secrets create ledgergate-request-state --data-file=-"
fi
# The service runs as the project's default compute account; it may read this one secret, nothing more.
run gcloud secrets add-iam-policy-binding ledgergate-request-state \
  --member "serviceAccount:$NUMBER-compute@developer.gserviceaccount.com" --role roles/secretmanager.secretAccessor
# Lab realm values for clients this deployment does not run (cards, the Section 7 partners): random each time.
LAB=$(python -c "import secrets; print(secrets.token_hex(24))")
run gcloud run deploy ledgergate-keycloak --image "$KEYCLOAK_IMAGE" --region "$REGION" --allow-unauthenticated \
  --port 8080 --memory 1Gi --max-instances 1 \
  --set-env-vars "KC_HOSTNAME=$KC_URL,LEDGERGATE_RESOURCE_URL=$LG_URL/mcp,KC_BOOTSTRAP_ADMIN_USERNAME=admin,KC_BOOTSTRAP_ADMIN_PASSWORD=$LAB,LEDGERGATE_EXCHANGE_SECRET=$LAB,CARDS_API_SECRET=$LAB,TIDEWATER_BROKER_SECRET=$LAB,BANK_RECONCILER_SECRET=$LAB"
# LedgerGate: production mode, the secret as the file /run/secrets/request-state (version 1, pinned), probes on
# /readyz and /healthz, one copy.
run gcloud run deploy ledgergate --image "$IMAGE" --region "$REGION" --allow-unauthenticated --max-instances 1 \
  --set-secrets "/run/secrets/request-state=ledgergate-request-state:1" \
  --set-env-vars "LEDGERGATE_ENV=production,LEDGERGATE_AUTH_ISSUER=$KC_URL/realms/ledgergate,LEDGERGATE_RESOURCE_URL=$LG_URL/mcp,LEDGERGATE_JWKS_URL=$KC_URL/realms/ledgergate/protocol/openid-connect/certs,LEDGERGATE_ALLOWED_HOSTS=${LG_URL#https://}" \
  --startup-probe "httpGet.path=/readyz,periodSeconds=2,failureThreshold=30" \
  --liveness-probe "httpGet.path=/healthz,periodSeconds=10"
echo "LedgerGate: $LG_URL/mcp   Keycloak: $KC_URL   check: curl $LG_URL/readyz"
