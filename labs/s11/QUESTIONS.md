# Lab s11 worksheet: limits and a load report

Everything runs on your machine with Docker. The gateway is the same file on both tracks (`gateway/envoy.yaml`);
only the server behind it differs. The contract tests are in `ci/contract-tests` (set up as in its README).

1. Start from the start tag: `git switch --detach s11-start`. Bring any other LedgerGate stack down
   (`docker compose down`), then start two copies behind the gateway:

```
docker compose -f compose.yaml -f compose.gateway.yaml up -d --build
```

2. Run the Section 11 contract tests (from `ci/contract-tests`):

```
.venv/Scripts/python -m pytest --base-url http://localhost:8080 --sign-in s11
```

   (On macOS or Linux the interpreter is `.venv/bin/python`.)

   At the start tag four tests fail. Two are about the copies: the gateway spreads one user's tool calls over
   both, so a replayed confirmation reaches the copy that never saw its first use, and it pays again. Two are
   the limits: there are none yet.
3. Close the first hole, in `gateway/envoy.yaml`, at `TODO(lab s11) 1`: send every tool call to the copy chosen
   by its user. Apply it with `docker compose -f compose.yaml -f compose.gateway.yaml restart gateway`.
4. Close the second, at `TODO(lab s11) 2`: a bucket per user (20 calls, refilled at 10 a second) and a bucket per
   user for `make_payment` (5 a minute). Restart the gateway, wait a minute (the payment buckets hold a minute),
   and run the tests of step 2 again. All of them must pass.
5. Load test. Switch the limits to counting only, so that you measure LedgerGate and not the limiter:

```
curl -X POST "http://localhost:9901/runtime_modify?gateway.limits.enforced=0"
```

   Fetch a token for each of `ada`, `bram`, `chen` and `dara` with your track's helper from lab s04, then run
   the load test at the rates in `REPORT.md`, three runs each, first with both copies, then with one
   (`docker compose -f compose.yaml -f compose.gateway.yaml stop ledgergate-b`). Fresh tokens before every run:
   they expire after five minutes. Keep `--no-deps`: without it, `run` starts the services the gateway
   depends on, including the copy you stopped.

```
docker compose -f compose.yaml -f compose.gateway.yaml run --rm --no-deps -e RATE=500 -e TOKEN_ADA=<token> -e TOKEN_BRAM=<token> -e TOKEN_CHEN=<token> -e TOKEN_DARA=<token> k6 run -q load.js
```

6. Fill in `REPORT.md` from the summaries k6 printed. Switch the limits back on
   (`gateway.limits.enforced=100`) or restart the gateway, then bring everything down with
   `docker compose -f compose.yaml -f compose.gateway.yaml down -v`.
7. Write what you observed into `answers.json` (numbers as numbers, text in quotes). Check it with the lab
   tests (Python: `uv run pytest tests/test_labs.py -k s11`; Java: `./mvnw test -Dtest=LabWorksheetTest -Dlab=s11`).

| Key | What to write |
|---|---|
| `replay_status_at_start` | In step 2, the `status` of the payment that the replayed confirmation produced |
| `copies_behind_the_gateway` | How many copies of LedgerGate the gateway sends requests to in step 1 |
| `status_when_limited` | In step 4, the HTTP status the gateway answers when a bucket is empty |
| `payment_calls_per_minute` | In step 4, how many `make_payment` calls one user may send in a minute |
| `gateway_store_header` | The value of the `x-gateway-cache` header on a tools list the gateway answered itself |
