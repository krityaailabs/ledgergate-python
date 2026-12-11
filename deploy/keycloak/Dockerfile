# Section 10, cloud labs only (D-10.7): Keycloak with the LedgerGate realm baked in, so one image starts it on any
# cloud. It runs in development mode: never do that in production (use your company's identity provider, or
# Keycloak with a database). Build from the repo root: docker build -f deploy/keycloak/Dockerfile -t ... .
FROM quay.io/keycloak/keycloak:26.8.2
COPY keycloak/ledgergate-realm.json /opt/keycloak/data/import/ledgergate-realm.json
# Behind the cloud's TLS front end: plain HTTP inside, trust its X-Forwarded headers. KC_HOSTNAME is set at deploy.
ENTRYPOINT ["/opt/keycloak/bin/kc.sh", "start-dev", "--import-realm", "--http-enabled=true", "--proxy-headers=xforwarded"]
