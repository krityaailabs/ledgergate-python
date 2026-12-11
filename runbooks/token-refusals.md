# Runbook: TokenRefusalsHigh

## What fired
LedgerGate refused more than one token every ten seconds, for one reason, for a minute (`observability/alerts.yml`).
Requests with no token at all (reason `missing`) are left out: every client's first request in a sign-in gets one.

## What it means for clients
Clients that were signed in are turned away: their assistants stop working although LedgerGate itself is up and its
health check is green. No tool runs, so no tool alert can see it.

## How bad
Page: act now. If every client is refused, LedgerGate is down for everyone.

## Look first
- Grafana, LedgerGate dashboard: "Refused requests by reason" (`ledgergate_auth_refusals_total`) and "Release".
  `$OB run --rm look query 'sum by (reason, http_response_status_code) (rate(ledgergate_auth_refusals_total[1m]))'`
- The reason tells you where to look:
  - `audience`, `issuer`, `signature`, `expired` (401): the token is not one LedgerGate accepts. Did LedgerGate's
    settings change (a release), or did the authorization server's (a client scope, its audience value, its keys)?
    A 401 is counted and logged, not audited: `$OB logs ledgergate | grep refusal_reason`. Neither names the
    client, so look at "Tool calls per second by client": whose calls stopped? Every client's, or one?
  - `scope` (403): a signed-in client lacks a scope for a tool. The audit log names the client and the tool:
    `$OB exec ledgergate tail -n 20 /var/lib/ledgergate/audit/ledgergate-audit.jsonl`.

Then answer: which tool? which clients (one, or all)? since when, and what changed then?

## Safe actions
- The refusals began with a LedgerGate release: roll back to the previous image.
- The change was made at the authorization server: ask its owners to undo it (Keycloak's admin events show who
  changed what). Clients get good tokens again within the token lifetime.
- One client only: contact that client's team and the authorization server's owners.

## Never
- Never widen LedgerGate's token check (accept any audience, skip the issuer or the signature) to make the errors
  stop. That turns an outage into a breach.
- Never give a client a broader scope than it had, to make its refusals stop.

## Who to tell
The teams whose assistants call LedgerGate, and the owners of the authorization server. Declare an incident at once
if every client is refused.

## Owner and last checked
LedgerGate operations team. Last checked: 2026-12-11 (Section 13 drill).
