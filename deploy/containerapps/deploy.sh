#!/usr/bin/env bash
# Section 10.5: the same two images on Azure Container Apps. Owner-action: needs an Azure subscription (free
# grant). No Azure Container Registry (Basic is a paid tier): both images are public on GitHub's registry.
# One copy (--max-replicas 1, D-10.1). Teardown: deploy/containerapps/teardown.sh
# usage: IMAGE=ghcr.io/...@sha256:... KEYCLOAK_IMAGE=ghcr.io/...@sha256:... bash deploy/containerapps/deploy.sh [--yes]
set -u
. "$(dirname "$0")/../common.sh"
need IMAGE; need KEYCLOAK_IMAGE
GROUP=${GROUP:-ledgergate-lab}; LOCATION=${LOCATION:-westeurope}; ENVNAME=ledgergate-env

run az extension add --name containerapp --upgrade
run az provider register --namespace Microsoft.App
run az group create --name "$GROUP" --location "$LOCATION"
run az containerapp env create --name "$ENVNAME" --resource-group "$GROUP" --location "$LOCATION" --logs-destination none
if [ "$YES" = 1 ]; then
  DOMAIN=$(az containerapp env show --name "$ENVNAME" --resource-group "$GROUP" --query properties.defaultDomain -o tsv)
else
  DOMAIN=ENVIRONMENT_DOMAIN
fi
# An app's address: https://<app>.<environment's default domain>
KC_URL=https://ledgergate-keycloak.$DOMAIN; LG_URL=https://ledgergate.$DOMAIN
LAB=$(python -c "import secrets; print(secrets.token_hex(24))")
run az containerapp create --name ledgergate-keycloak --resource-group "$GROUP" --environment "$ENVNAME" \
  --image "$KEYCLOAK_IMAGE" --ingress external --target-port 8080 --min-replicas 0 --max-replicas 1 \
  --cpu 0.5 --memory 1.0Gi \
  --env-vars "KC_HOSTNAME=$KC_URL" "LEDGERGATE_RESOURCE_URL=$LG_URL/mcp" "KC_BOOTSTRAP_ADMIN_USERNAME=admin" \
    "KC_BOOTSTRAP_ADMIN_PASSWORD=$LAB" "LEDGERGATE_EXCHANGE_SECRET=$LAB" "CARDS_API_SECRET=$LAB" \
    "TIDEWATER_BROKER_SECRET=$LAB" "BANK_RECONCILER_SECRET=$LAB"
# The request-state key: an app secret, mounted with the app's other secrets as files in /run/secrets (the file is
# named after the secret). Lab only: in production, reference it from Key Vault (keyvaultref:) instead.
if [ "$YES" = 1 ]; then SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(48))"); else SECRET='<generated>'; fi
run az containerapp create --name ledgergate --resource-group "$GROUP" --environment "$ENVNAME" \
  --image "$IMAGE" --ingress external --target-port 8080 --min-replicas 0 --max-replicas 1 \
  --secrets "request-state=$SECRET" --secret-volume-mount /run/secrets \
  --env-vars "LEDGERGATE_ENV=production" "LEDGERGATE_AUTH_ISSUER=$KC_URL/realms/ledgergate" \
    "LEDGERGATE_RESOURCE_URL=$LG_URL/mcp" \
    "LEDGERGATE_JWKS_URL=$KC_URL/realms/ledgergate/protocol/openid-connect/certs" \
    "LEDGERGATE_ALLOWED_HOSTS=${LG_URL#https://}"
# Probes (startup and readiness on /readyz, liveness on /healthz) are not create flags: apply them from YAML.
run az containerapp update --name ledgergate --resource-group "$GROUP" --yaml deploy/containerapps/probes.yaml
echo "LedgerGate: $LG_URL/mcp   Keycloak: $KC_URL   check: curl $LG_URL/readyz"
