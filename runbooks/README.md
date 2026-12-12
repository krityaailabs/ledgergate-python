# Runbooks (Section 13.2)

One page per alert. Each alert in `observability/alerts.yml` names its page in the annotation `runbook_url`, so the
page arrives with the alert. Every page has the same eight fields, in this order:

1. **What fired**: the alert and its rule, in one line.
2. **What it means for clients**: in the words of the people on the other end.
3. **How bad**: page (act now) or ticket (working hours).
4. **Look first**: links and commands, then three questions: which tool? which clients? since when, and what
   changed then?
5. **Safe actions**: what you may do without knowing the cause, each with its exact command.
6. **Never**: what you must not do, even when it would make the errors stop.
7. **Who to tell**: the people who depend on LedgerGate, and when to declare an incident.
8. **Owner and last checked**: a team and a date. After every incident or drill, the person on call updates the page.

Addresses on a lab machine: Grafana `http://localhost:3000`, Jaeger `http://localhost:16686`, Prometheus
`http://localhost:9090`. `OB` below stands for `docker compose -f compose.yaml -f compose.observability.yaml`.
The audit log is the file `LEDGERGATE_AUDIT_FILE` names; in the lab's compose file that is
`/var/lib/ledgergate/audit/ledgergate-audit.jsonl` inside the `ledgergate` container (the `audit` volume). In
production, use the path your deployment mounts.

| Alert | Page |
|---|---|
| `ToolErrorRatioHigh` | [tool-errors.md](tool-errors.md) |
| `ToolLatencyHigh` | [tool-latency.md](tool-latency.md) |
| `TokenRefusalsHigh` | [token-refusals.md](token-refusals.md) |
