# Lab s13 worksheet: find the fault from telemetry

Everything runs on your machine with Docker. The drill (`labs/s13/drill.sh` and `drill.py`), the runbooks
(`runbooks/`) and the observability stack are the same on both tracks; only the server differs.
Addresses: Grafana `http://localhost:3000`, Jaeger `http://localhost:16686`, Prometheus `http://localhost:9090`.
Below, `OB` stands for `docker compose -f compose.yaml -f compose.observability.yaml`.

**The rule of the drill:** find the fault from the dashboard, the traces, the logs and the audit log, the way you
would in production. Do not read `drill.sh`, `drill.py` or `labs/s13/.drill/`: they hold the answer.

1. Start from the start tag: `git switch --detach s13-start`. Bring any other LedgerGate stack down, then:

```
docker compose -f compose.yaml -f compose.observability.yaml up -d --build
```

   The drill's container signs in at the same addresses as your browser, through the host's network. On Docker
   Desktop, host networking must be switched on in its settings.
2. Run the lab tests (Python: `uv run pytest tests/test_labs.py -k s13`; Java: the `s13` tests of
   `LabWorksheetTest`). At the start tag eight fail: two because of the `TODO(lab s13)` lines below, and the six
   worksheet answers, which stay empty until you fill them in.
3. Finish what the operations team left undone:
   - In `observability/alerts.yml`, add the alert `TokenRefusalsHigh`: the rate of refused tokens over one minute,
     summed by `reason`, from `ledgergate_auth_refusals_total`, leaving out the reason `missing` (every client's
     first request in a sign-in carries no token), above 0.1 a second, for one minute, severity `page`, with
     `runbook_url: "runbooks/token-refusals.md"`.
   - In `runbooks/token-refusals.md`, fill in the five fields marked `TODO(lab s13)`. Use `runbooks/tool-errors.md`
     as a model. Under "Look first", say where each kind of reason leads you: a 401 is counted and logged but not
     audited; a 403 for a missing scope is also in the audit log, with the client.
   Run the lab tests again until the two `s13` code tests pass, then load the new rule: `$OB restart prometheus`.
4. Run the drill with seed 2:

```
bash labs/s13/drill.sh start 2
```

   It starts traffic from two clients (Dara through the bank's assistant, `ledgergate-lab`, and the bank's
   reconciliation job, `bank-reconciler`), waits two minutes, and then something goes wrong. Wait for an alert
   (Grafana's Alerts panel, or `$OB run --rm look alerts`), open its runbook, and follow it.
   **alert_fired**: the name of the alert that fires.
   **refusal_reason**: the reason on the refusals that rose.
   **refused_status**: the HTTP status of those refusals.
   **in_audit_log**: are those refused requests in the audit log? `yes` or `no`.
   **cause**: one of `downstream-latency`, `downstream-errors`, `token-audience-config`, `client-scope-removed`,
   `signing-key-rotation`, `breaking-tool-change`, `noisy-client`.
5. Write the incident record: copy `labs/s13/incident.example.json` to `labs/s13/incident.json` and fill in every
   field. Then:

```
bash labs/s13/drill.sh check
```

   It names the fields that are wrong, never the right answers. Fix them from the telemetry, not by guessing.
   **check_verdict**: the first word the check prints once every field is right.
6. End the drill: `bash labs/s13/drill.sh stop`. Run the lab tests: every `s13` test passes.
7. Optional: run it again without a seed (`bash labs/s13/drill.sh start`), and solve a fault you have not seen.
   Stop it the same way.
