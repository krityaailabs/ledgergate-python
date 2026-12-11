# Runbook: ToolLatencyHigh

## What fired
The slowest 5% of one tool's calls took more than one second over the last minute, for a minute
(`observability/alerts.yml`).

## What it means for clients
Assistants wait for that tool; a customer waits for the assistant. Some clients give up and report a failure.

## How bad
Page: act now. Slowness often comes before errors (timeouts).

## Look first
- Grafana, LedgerGate dashboard: "Tool call latency, 95th percentile" (by tool): one tool or all of them?
  "Tool calls per second by client": which clients call that tool? And "Release".
- Jaeger: service `ledgergate`, operation `tools/call <tool>`, sort by duration; open a slow trace. Where does the
  time go: in LedgerGate's own span, or in a child span (the Cards API, Keycloak)?
- `$OB run --rm look trace <trace id>` prints each span with its duration.

Then answer: which tool? which clients? since when, and what changed then?

## Safe actions
- The time sits in a service behind the tool: tell its owners; LedgerGate needs no change.
- All tools are slow and a release came just before: roll back to the previous image.

## Never
- Never retry payments by hand to "push them through". A slow payment may still complete; look it up in the audit log.
- Never raise the alert's threshold during an incident to make it stop.

## Who to tell
The teams whose assistants call LedgerGate, and the owner of the slow service. Declare an incident when customers
can see it or a second team is needed.

## Owner and last checked
LedgerGate operations team. Last checked: 2026-12-11 (Section 13 drill).
