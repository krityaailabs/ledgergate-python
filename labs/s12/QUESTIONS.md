# Lab s12 worksheet: instrument LedgerGate

Everything runs on your machine with Docker. The observability stack (`compose.observability.yaml`, the
`observability/` folder) and the lab scripts in this folder are the same on both tracks; only the server differs.
Addresses: Grafana `http://localhost:3000`, Jaeger `http://localhost:16686`, Prometheus `http://localhost:9090`.

1. Start from the start tag: `git switch --detach s12-start`. Bring any other LedgerGate stack down
   (`docker compose down`), add the new line of `.env.example` (`GRAFANA_ADMIN_PASSWORD`) to your `.env`, then:

```
docker compose -f compose.yaml -f compose.observability.yaml up -d --build
```

2. Run the lab tests (Python: `uv run pytest tests/test_labs.py -k s12`; Java: the `s12` tests of
   `LabWorksheetTest`). At the start tag eleven fail: four because of the three `TODO(lab s12)` lines
   below, and the seven worksheet answers, which stay empty until you fill them in.
3. Fill them in (Python: `src/ledgergate/telemetry.py` and `src/ledgergate/audit.py`; Java:
   `src/main/java/labs/ledgergate/observe/Telemetry.java` and `Audit.java`):
   - the error type: a tool result with `isError` true is the error type `tool_error`.
     Until then a tool error counts as a success on the metric, and no alert can see it.
   - the client label: only the clients in `KNOWN_CLIENTS` keep their name on a metric; any other is `other`.
   - the record hash: the SHA-256 of the record's canonical JSON, without its `hash`.
   Run the lab tests again until the `s12` tests pass, then rebuild:
   `docker compose -f compose.yaml -f compose.observability.yaml up -d --build ledgergate`.
4. Get a token for Dara with your track's helper from lab s04, and send a minute of traffic:

```
docker compose -f compose.yaml -f compose.observability.yaml run --rm -e TOKEN=<token> -e SECONDS=60 traffic
```

   In Jaeger, open the `last trace` the summary printed for `list_cards`.
   **span_name_list_cards**: the name of LedgerGate's SERVER span in that trace.
   **services_in_list_cards_trace**: the services in that trace, in alphabetical order, separated by ", ".
5. Break the Cards API: put `CARDS_FAULT=error` in `.env`, then
   `docker compose -f compose.yaml -f compose.observability.yaml up -d cards`. Get a fresh token and send 150
   seconds of traffic (`-e SECONDS=150`). Open a new `list_cards` trace in Jaeger.
   **http_status_with_cards_error**: the HTTP status the traffic script counted for those calls (it prints how
   many were not 200).
   **error_type_with_cards_error**: the `error.type` on LedgerGate's `tools/call list_cards` span.
   **alert_with_cards_error**: the alert firing in Prometheus (Alerts page) or on the Grafana dashboard.
6. Make it slow instead: `CARDS_FAULT=slow` in `.env`, `up -d cards` again, wait two minutes for the first alert
   to clear, then send 150 seconds of traffic with a fresh token.
   **alert_with_cards_slow**: the alert firing now.
   Set `CARDS_FAULT=` (empty) and `up -d cards` when you are done.
7. The audit log. Check it with the separate verifier:

```
docker compose -f compose.yaml -f compose.observability.yaml run --rm audit-check
```

   It must say the chain is intact. Now change one character of the first record, as an intruder would:

```
docker compose -f compose.yaml -f compose.observability.yaml exec ledgergate sed -i '1s/"time":"20/"time":"19/' /var/lib/ledgergate/audit/ledgergate-audit.jsonl
```

   **audit_check_after_edit**: the line `audit-check` prints now.
   (LedgerGate keeps appending to the broken chain. To start a clean log for the rest of the course:
   `docker compose -f compose.yaml -f compose.observability.yaml down -v`.)
8. Fill in `answers.json` and run the lab tests once more: every `s12` test must pass.
