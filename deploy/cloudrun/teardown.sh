#!/usr/bin/env bash
# Section 10.4: remove everything deploy.sh created, the same day. usage: PROJECT=... bash deploy/cloudrun/teardown.sh [--yes]
set -u
. "$(dirname "$0")/../common.sh"
need PROJECT
REGION=${REGION:-us-central1}
run gcloud run services delete ledgergate --region "$REGION" --project "$PROJECT" --quiet
run gcloud run services delete ledgergate-keycloak --region "$REGION" --project "$PROJECT" --quiet
run gcloud secrets delete ledgergate-request-state --project "$PROJECT" --quiet
