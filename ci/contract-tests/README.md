# LedgerGate contract tests

Black-box tests. They talk to a running LedgerGate server over HTTP only and know
nothing about the language behind it. Both `repo-python` and `repo-java` must pass
the same files at the same tag (the parity rule).

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # macOS/Linux: .venv/bin/python
.venv/Scripts/python -m pytest --base-url http://localhost:8080
```

From Section 4 on, LedgerGate asks for an access token. Add `--sign-in`: on a 401 the tests then sign in the way
an MCP client does (the server's metadata, Keycloak's metadata, the code flow with PKCE) as the realm's test user
`dara`, and retry. Keycloak must be running with the realm from the repo's `keycloak/` folder. `--user` and
`--password` choose another test user. Without `--sign-in`, a server before Section 4 works as before.

```
.venv/Scripts/python -m pytest --base-url http://localhost:8080 --sign-in
```

`sNN/` holds the tests added in section NN. A server at tag `sNN` must pass every folder up to and including `sNN`; run one folder by naming it, for example `pytest s01`.

From Section 5 on, `s05/` signs in through three kinds of client (pre-registered, a Client ID Metadata Document,
Dynamic Client Registration) and answers Keycloak's consent screen. It needs the stack's `client-site` service,
which serves the metadata document Keycloak fetches (`compose.yaml` from tag `s05`).

From Section 6, `s06/` checks per-tool scopes, step-up and the Cards API (it needs `--sign-in`, and the stack's `cards`
service on `--cards-url`, default `http://127.0.0.1:8190`). A tool answers only for the signed-in customer, so
the older tests that read another customer's data sign in as that customer: `conftest.py` has the clients `ada`,
`bram` and `chen` next to `http` (Dara), and `fetch_token(base_url, user, scope)` for tests of a 403, which need a
token with exactly the scopes they name. The shared sign-in reads the challenge's `scope` first and, on a 403
`insufficient_scope`, signs in again for the union and retries once.

From Section 8, `s08/` attacks the server over HTTP the way the lab's red team does (it needs `--sign-in` and the
stack's `merchant-site` and `core-admin` services, `compose.yaml` from tag `s08`): `read_payment_request` on a known
merchant, four links that are not from a known merchant, an open redirect, a slow and a huge answer, a payment request
with a hidden line, six references with hidden text sent to `make_payment`, and a foreign `Origin` (403). Error texts are
compared by their ending, because the Python SDK prefixes "Error executing tool <name>: ", and none may name an internal
host or address. At `s08-start` exactly seven fail: the redirect and the six hidden-text references.

From Section 11, `s11/` checks the gateway in front of two copies (routing by user, limits, the gateway's store). It
needs the gateway stack, `docker compose -f compose.yaml -f compose.gateway.yaml up -d --build`, and skips on a
stack without it. Start it fresh, or wait a minute after another run: the payment buckets hold a minute.

From Section 12, `s12/` checks what the server reports, by reading the observability backends: the server span and
its parent from `_meta`, a tool error on the span and on the duration metric, one trace across LedgerGate, Keycloak
and the Cards API, the metric labels (never a customer or an account), the refusal counter, the two alert rules and
`service.version`. It needs the observability stack, `docker compose -f compose.yaml -f compose.observability.yaml
up -d --build`, and `--sign-in`; it skips when Jaeger cannot be reached (`--jaeger-url`, `--prometheus-url`). At
`s12-start` the tool-error metric test fails.

From Section 13, `s13/` checks operations: every alert rule names a runbook page in the repo, the `TokenRefusalsHigh`
rule is loaded and counts refusals by reason but not requests with no token, and a bad token moves the counter the
alert reads while a missing one does not. It needs the same observability stack and skips when Prometheus cannot be
reached. At `s13-start`, where the alert is not written yet, all three fail.

`final/` holds checks for fixes made after tag `s14` (the final pass, branch `solutions`): run it with the other folders against that branch; its gateway and observability checks skip on a stack without them.
