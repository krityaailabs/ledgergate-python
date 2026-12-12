# LedgerGate (Python track)

The MCP server of a fictional retail bank, built with the official MCP Python SDK. Lab code for the course "Production MCP Servers: OAuth, Deployment & Observability". Protocol baseline: MCP specification revision 2026-07-28.

## Run it

You need Docker. For the local commands you also need Python 3.13 and uv.

```
cp .env.example .env
docker compose up -d --build
curl http://localhost:8080/healthz
```

| Service | Address |
|---|---|
| LedgerGate MCP endpoint | http://localhost:8080/mcp |
| LedgerGate health | http://localhost:8080/healthz |
| Keycloak | http://localhost:8180 |
| MCP Inspector | http://localhost:6274 (the full address with its token is in `docker compose logs inspector`) |

Stop everything with `docker compose down`.

## Local commands

```
uv sync
uv run pytest tests/test_server.py
uv run pytest tests/test_labs.py -k s03
uv run uvicorn ledgergate.server:app --port 8080
```

Stop the `ledgergate` container first if you run the server locally; both use port 8080.

## Branches and tags

A fresh clone is on `main`, which is the Section 0 start state. The finished states are on tags.

- `solutions`: the finished course (tag `s14`) plus the final-pass fixes.

| Tag | State |
|---|---|
| `s00-start` (same as `main`) | Section 0 lab not done: `labs/s00/answers.json` is empty, so the lab check fails |
| `s00` | Section 0 lab done |
| `s01-start` | Section 1 lab not done: `labs/s01/answers.json` is empty |
| `s01` | Section 1 lab done |
| `s02-start` | Section 2 lab not done: `list_transactions` does not page yet (`TODO(lab s02)`) and `labs/s02/answers.json` is empty |
| `s02` | Section 2 lab done: paging works and the worksheet is filled in |
| `s03-start` | Section 3 lab not done: a payment confirmation can be used twice (`TODO(lab s03)`) and `labs/s03/answers.json` is empty |
| `s03` | Section 3 lab done: a confirmation works once and the worksheet is filled in |
| `s04-start` | Section 4 lab not done: LedgerGate accepts a token issued for another server (`TODO(lab s04)`) and `labs/s04/answers.json` is empty |
| `s04` | Section 4 lab done: only tokens issued for LedgerGate are accepted and the worksheet is filled in |
| `s05-start` | Section 5 lab not done: the client helper accepts an authorization response from any issuer (`TODO(lab s05)`) and `labs/s05/answers.json` is empty |
| `s05` | Section 5 lab done: the helper refuses a response from the wrong issuer and the worksheet is filled in |
| `s06-start` | Section 6 lab not done: `list_transactions` needs no scope and shows any customer's account (`TODO(lab s06)` in `auth.py` and `tools/transactions.py`), and `labs/s06/answers.json` is empty |
| `s06` | Section 6 lab done: every tool that reads or moves money needs its scope and answers for the signed-in customer; the worksheet is filled in |

From Section 1 on, start each lab on your own branch: `git switch --detach sNN-start`, then `git switch -c my-sNN`. Commit your worksheet before you switch to the next tag. A finish tag holds a filled-in worksheet. It is the answer key, so open it after you have tried.

## Settings

`.env` holds the ports and two local-only test values. If port 8080 is taken on your machine, change `LEDGERGATE_PORT` in `.env` and use that port in every command.

## What is here

**Sections 0 and 1:** a preview with two tools that touch no customer data, `get_branch_hours` and `book_branch_appointment`. In Section 1 you talk to the server with curl and read every header.

**Section 2 (LedgerGate v0):** three read-only tools on the bank's synthetic data. `list_accounts` takes a customer id; `get_account` takes an account id; `list_transactions` takes an account id, a page size (`limit`, 1 to 50) and a `cursor`, and returns one page with a `next_cursor`. Every tool has an output schema, and a failed lookup comes back as a tool error that says what to do next.

- `src/ledgergate/server.py` wires the server together; it holds no tools.
- `src/ledgergate/bank/` holds the bank's synthetic data (`bank.json`, shared with the Java track) and its types.
- `src/ledgergate/tools/` holds the tools, one module per area: `branches.py`, `accounts.py`, `transactions.py`.

**Section 3 (tool design for agents):** `make_payment` moves money between two accounts. It takes a required `idempotency_key`, so a retry with the same key pays once; it is marked destructive; it asks the user to confirm with an input-required result, and the confirmation is bound to the caller and the exact request, expires after 120 seconds (`LEDGERGATE_REQUEST_STATE_TTL_SECONDS`) and works once. Until sign-in arrives in Section 4, the caller is the `customer_id` argument. Payments use customer `C-1004`. Idempotency records and used confirmations live in the server process, so they hold for one copy only.

**Section 4 (OAuth 2.1 foundations):** every call to `/mcp` needs an access token from Keycloak; `/healthz` stays open. Keycloak imports the realm in `keycloak/ledgergate-realm.json` on its first start (allow 20 to 40 seconds). `src/ledgergate/auth.py` checks each token before any tool runs: the signature against Keycloak's published keys, the issuer, the expiry (10 seconds of clock skew) and, after the lab, the audience. A request without a valid token gets a 401 whose `WWW-Authenticate` header points at the metadata document, `http://localhost:8080/.well-known/oauth-protected-resource/mcp`, which names Keycloak. The payment's confirmation is bound to the signed-in user (the token's `sub`). Get a token with `uv run python labs/s04/get_token.py dara` and send it as `Authorization: Bearer <token>`.

**Section 5 (client registration):** one LedgerGate, three ways for a client to get a client ID at Keycloak. `ledgergate-lab` is pre-registered in the realm. Budget Helper, a client the bank has never met, is known by the URL of its metadata document, `http://client-site/budget-helper.json` (Client ID Metadata Documents; the `client-site` service serves the `client-site/` folder; Keycloak's CIMD feature is experimental and switched on in `compose.yaml`). Budget Helper can also register itself through Dynamic Client Registration, which the 2026-07-28 specification deprecates and keeps for older authorization servers. Every client must use PKCE with S256, and Keycloak asks the user to consent to a client the bank did not set up. `labs/s05/connect.py` reaches LedgerGate by any route (`uv run python labs/s05/connect.py pre-registered|cimd|dcr|auto`) and checks the issuer of every authorization response (RFC 9207); `--mix-up` sends the browser to another issuer's address. A payment confirmation now belongs to the client it was asked through, as well as to the user. The lab and the realm allow `http` client IDs for `client-site` only; real clients use `https`.

The realm's test users are `ada`, `bram`, `chen` and `dara` (customers C-1001 to C-1004); each password is the user name followed by `-local-only`. They exist only in this lab realm. Keycloak's admin console is at http://localhost:8180 with the admin user from `.env`.

All data is synthetic. LedgerGate is not a real bank.

**Section 6 (authorization inside the server):** a valid token is not enough. Each tool names the scope it needs: `list_accounts`, `get_account`, `list_transactions` and `list_cards` need `accounts:read`, `make_payment` needs `payments:write`, and the branch tools need only a valid token. A token without the scope gets `403` with `error="insufficient_scope"` and the scope the tool needs; the client asks for the union of the old and the new scopes and tries again (step-up). The server publishes `ledgergate` and `accounts:read` as `scopes_supported`; payments are asked for later. A tool answers only for the customer in the token's `customer_id` claim: another customer's id or account is answered like an unknown one. `list_cards` calls the Cards API (service `cards`, port 8190 on your machine) for the signed-in user with a token LedgerGate gets by token exchange; it never forwards the user's own token, and the Cards API refuses it. `labs/s06/connect.py` signs in as a test user, calls a tool, steps up on a 403 and replays a payment confirmation as another user or without the scope (`uv run python labs/s06/connect.py --tool make_payment --replay-as ada`).

**Section 11 (gateways and scale):** `compose.gateway.yaml` runs two copies of LedgerGate behind a gateway (Envoy,
`gateway/envoy.yaml`), published on LedgerGate's usual port; the copies have no port of their own:
`docker compose -f compose.yaml -f compose.gateway.yaml up -d --build`. The gateway sends each user's tool calls to
one copy (payment records and used confirmations live inside a copy), limits each user and each user's payments
(429 with `Retry-After`), answers `tools/list` from its own store while the server's caching hint allows, and
leaves every other check to LedgerGate. Its counters are on `http://localhost:9901/stats/prometheus` (lab only).
`labs/s11/load.js` is the load test (k6, run through the `k6` service); `labs/s11/REPORT.md` is the report template.

**Section 12 (observability):** `compose.observability.yaml` adds the OpenTelemetry Collector, Jaeger (traces,
http://localhost:16686), Prometheus (metrics and the two alert rules, http://localhost:9090) and Grafana (the
LedgerGate dashboard, http://localhost:3000, readable without signing in):
`docker compose -f compose.yaml -f compose.observability.yaml up -d --build`. LedgerGate sends traces and metrics
over OTLP only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, which the overlay does; Keycloak and the Cards API join the
same traces. The code is in `src/ledgergate/telemetry.py` (setup, the duration metric, the refusal counter), `src/ledgergate/audit.py` and `src/ledgergate/logs.py`; the SDK makes the span of each MCP request. Every tool call, and every request a signed-in user is refused for a missing scope, is also written to the audit
log, a hash chain on the `audit` volume; `docker compose -f compose.yaml -f compose.observability.yaml run --rm
audit-check` checks it. `CARDS_FAULT=error` or `slow` in `.env` breaks the Cards API on purpose (apply it with
`up -d cards`). The lab helpers `traffic`, `look` and `audit-check` are in `labs/s12/`.

**Section 13 (operating in production):** one runbook page per alert in `runbooks/`, each with the same eight
fields; every alert in `observability/alerts.yml` names its page in `runbook_url`. A third alert,
`TokenRefusalsHigh`, watches refused tokens by reason (a refused request runs no tool, so the tool alerts cannot see
it). The dashboard has a panel of tool calls by client. `labs/s13/drill.sh` runs the incident drill on the
observability stack: traffic from two clients (`ledgergate-lab` for Dara, `bank-reconciler`), then one fault chosen
by a seed, found from the telemetry alone and written down in `labs/s13/incident.json`
(`bash labs/s13/drill.sh start [seed]`, `check`, `stop`). Its container uses the host's network, so it signs in at
the same addresses as a browser; on Docker Desktop, switch host networking on.
