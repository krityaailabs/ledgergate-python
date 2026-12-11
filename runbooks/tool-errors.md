# Runbook: ToolErrorRatioHigh

## What fired
More than 20% of one tool's calls failed over the last minute, for a minute (`observability/alerts.yml`). Caller
mistakes (invalid params, unknown tool and the other caller-fault codes) are not counted.

## What it means for clients
Assistants get failed answers from that tool: a customer asks about their accounts or cards and the assistant has
to say it cannot tell them. The HTTP status is still 200, so an HTTP dashboard looks healthy.

## How bad
Page: act now. A payment tool in this alert is worse than a read tool: money may be waiting.

## Look first
- Grafana, LedgerGate dashboard: "Tool error ratio" (by tool), "Tool calls per second by client" (by client, tool
  and error type) and "Release".
- Jaeger: service `ledgergate`, tag `error=true`, the tool's span `tools/call <tool>`; open one trace and look at
  the child spans (the Cards API, Keycloak): which one failed?
- Logs of a failed call: `$OB logs ledgergate | grep <trace id>`.
- `$OB run --rm look alerts` and `$OB run --rm look trace <trace id>` print the same from the command line.

Then answer: which tool? which clients? since when, and what changed then (a release, a change to a service that
tool calls)?

## Safe actions
- The errors began with a release: roll back to the previous image (`docker compose ... up -d` from the previous tag).
- The errors come from a service behind the tool (a child span failed): tell its owners; LedgerGate needs no change.
- One client only: contact that client's team; nothing to change on the server.

## Never
- Never replay a payment by hand. Look its outcome up in the audit log; payment keys and confirmations are
  single-use for a reason (Section 3).
- Never switch off a check (token, scope, customer filter) to see whether the errors stop.

## Who to tell
The teams whose assistants call LedgerGate, and the owner of the failing tool. Declare an incident when a second
team is needed, when customers can see it, or when it is not understood after an hour; declaring early is cheap.

## Owner and last checked
LedgerGate operations team. Last checked: 2026-12-11 (Section 13 drill).
