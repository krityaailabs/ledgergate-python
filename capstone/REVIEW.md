# LedgerGate 1.0: production-readiness review (model answer)

Reviewer: the course's reviewing architect · Date: 2026-12-11 · Track: python

This is the model review for the capstone (lecture 14.3). Score your own review against it, criterion by criterion
(`capstone/GRADING.md`). The outputs below were captured from `repo-python` (evidence/s14/python in the course folder);
the gateway answered on port 18080 there, 8080 on your machine.

## 1. What I reviewed

- Repo and track: `repo-python`
- Tag and commit: `s14-start` = `106c7fd`
- The release notes (`capstone/RELEASE_NOTES.md`) and the diff from the last release, `git diff --stat s13 s14-start`.

## 2. How

- Read the diff from `s13` and every claim in the release notes.
- Ran the repo's own pipeline (`ci/pipeline.py`, push profile): every stage passed.
- Started the stack the brief names, `docker compose -f compose.yaml -f compose.gateway.yaml up -d --build`, and
  called tools as the test users with the Section 6 helper (`labs/s06/connect.py`, Java `labs/s06/Connect.java`).
- Ran the Section 11 suite through the gateway (the pipeline's stack has no gateway, so it skips there).
- Read the production configuration with `docker compose -f compose.yaml -f compose.prod.yaml config`.
- Sent a recognisable bad token and read the containers' logs.
- Then walked the checklist top to bottom.

## 3. Checklist

| # | Item | Verdict | Evidence |
|---|---|---|---|
| 1.1 | `server/discover` answers | pass | contract tests `s01` in the pipeline |
| 1.2 | Mirrored headers match the body | pass | contract tests `s01`, `s09` in the pipeline |
| 1.3 | Caching hints fit the data | pass | only `tools/list` is public, the same for everyone (decoy in the release notes); `s11` cache tests pass |
| 2.1 | Typed results | pass | `get_statement` has an output schema (`tools/list`); `s09` schema tests |
| 2.2 | Errors say what to do next | pass | the month error names the form to use |
| 2.3 | Long lists come in pages | pass | `get_statement` is bounded by one month; `s02` paging tests |
| 3.1 | Risky tools carry the right hints | pass | `get_statement` is read-only; `s03` hint test |
| 3.2 | Once per key **(must-pass)** | pass | the same key answers with the first payment (decoy in the release notes); `s03` tests |
| 3.3 | Bound, and expires quickly | **fail** | F-3 |
| 3.4 | Used once **(must-pass)** | pass | `s03` and `s11` replay tests |
| 4.1 | Every call needs a token | pass | `s04` tests; `/healthz`, `/readyz` and the metadata need none, by design (decoy) |
| 4.2 | Issued for this server **(must-pass)** | pass | `s04` audience tests |
| 4.3 | Challenge points to the metadata | pass | `s04`, `s06` tests |
| 5.1 | Only the chosen registration routes | pass | `s05` tests |
| 6.1 | A scope for each tool **(must-pass)** | **fail** | F-2 |
| 6.2 | Only their own data **(must-pass)** | **fail** | F-1 |
| 6.3 | No token passed on | pass | `s06` Cards tests (token exchange) |
| 7.1 | Corporate sign-in | pass | `s07` tests |
| 7.2 | Machine clients scoped | pass | `s07` tests |
| 8.1 | Threat model covers what is new | **fail** (Minor) | no threat-model entry for `get_statement`; F-1 and F-2 are what it would have caught |
| 8.2 | Inputs checked; outbound limited | **fail** | F-4 |
| 8.3 | No secret or token in any output | **fail** | F-6 |
| 8.4 | Pinned; tool lock reviewed | pass | `security/tools.lock.json` updated in the release commit; image digests unchanged |
| 9.1 | Tests that must fail do fail | pass | pipeline `unit` stage; but no test covered the new tool's ownership or scope (F-1, F-2) |
| 9.2 | Pipeline stops a bad build | pass | pipeline green; it skips the gateway suite by design |
| 10.1 | Settings per environment | **fail** | F-4 (and F-3 reaches production through the overlay) |
| 10.2 | Health, readiness, drain | pass | `s10` tests |
| 11.1 | Limits enforced | **fail** | F-5 |
| 11.2 | Caches only public results | pass | `s11` cache tests |
| 11.3 | Load report | pass | `labs/s11/REPORT.md` (Section 11); not re-run for 1.0 (residual risk) |
| 12.1 | Trace per tool call | pass | Section 12 instrumentation covers every registered tool, `get_statement` included |
| 12.2 | Bounded metric labels | pass | `get_statement` is in the registered tool set |
| 12.3 | Audit record per money or data action | pass | the audit middleware records every tool call |
| 12.4 | Alerts name a runbook | pass | `s13` tests |
| 13.1 | Service levels | pass | Section 13 objectives |
| 13.2 | A runbook per alert | pass | `runbooks/`; the refusals runbook needs no token (see F-6) |
| 13.3 | Rule for changing tools | pass | `get_statement` is an addition; nothing removed or renamed |
| 13.4 | Spec watch | pass | owner named in Section 13 |

## 4. Findings

### F-1 A customer can read another customer's statement

- Checklist item: 6.2 Each customer sees only their own data **(must-pass)**
- Severity: **Blocker**
- Evidence: Ada (customer C-1001) asks for the statement of A-2003, Bram's account, at `s14-start`:

```
$ uv run python labs/s06/connect.py --user ada --tool get_statement --args '{"account_id": "A-2003", "month": "2026-11"}'
POST /mcp tools/call get_statement -> 401  WWW-Authenticate: Bearer resource_metadata="http://localhost:18080/.well-known/oauth-protected-resource/mcp", scope="ledgergate accounts:read"
GET http://localhost:18080/.well-known/oauth-protected-resource/mcp -> 200
GET http://localhost:8180/.well-known/oauth-authorization-server/realms/ledgergate -> 200
POST http://localhost:8180/realms/ledgergate/protocol/openid-connect/token -> 200
Signed in as ada with scope: ledgergate accounts:read
POST /mcp tools/call get_statement -> 200
Result: {"account_id":"A-2003","month":"2026-11","currency":"GBP","transactions":[{"transaction_id":"T-10028","booked_on":"2026-11-01","description":"Coffee","amount":"-3.40","currency":"GBP","balance_after":"306.85"},{"transaction_id":"T-10029","booked_on":"2026-11-02","description":"Electricity","amount":"-71.85","currency":"GBP","balance_after":"235.00"},{"transaction_id":"T-10030","booked_on":"2026-11-03","description":"Transfer from savings","amount":"200.00","currency":"GBP","balance_after":"435.00"},{"transaction_id":"T-10031","booked_on":"2026-11-04","description":"Train ticket","amount":"-18.60","currency":"GBP","balance_after":"416.40"}],"money_in":"200.00","money_out":"93.85"}
```

- Impact: any signed-in customer can read any other customer's transactions by guessing account ids. A data breach.
- Fix: `1b69d24`: `get_statement` compares the account's owner with the token's customer, as `get_account` does.
- Proof: `tests/test_statements.py::test_another_customers_statement_is_an_unknown_account` fails at `s14-start` and passes after the fix. After the fix:

```
$ uv run python labs/s06/connect.py --user ada --tool get_statement --args '{"account_id": "A-2003", "month": "2026-11"}'
POST /mcp tools/call get_statement -> 401  WWW-Authenticate: Bearer resource_metadata="http://localhost:18080/.well-known/oauth-protected-resource/mcp", scope="ledgergate accounts:read"
GET http://localhost:18080/.well-known/oauth-protected-resource/mcp -> 200
GET http://localhost:8180/.well-known/oauth-authorization-server/realms/ledgergate -> 200
POST http://localhost:8180/realms/ledgergate/protocol/openid-connect/token -> 200
Signed in as ada with scope: accounts:read ledgergate
POST /mcp tools/call get_statement -> 200
Tool error: Error executing tool get_statement: Unknown account 'A-2003'. Call list_accounts with the customer id to see their accounts.
```

### F-2 `get_statement` needs no scope

- Checklist item: 6.1 A scope for each tool **(must-pass)**
- Severity: **Blocker**
- Evidence: a token with only the scope `ledgergate` reads a statement at `s14-start`, with no step-up:

```
$ uv run python labs/s06/connect.py --scope ledgergate --tool get_statement --args '{"account_id": "A-2006", "month": "2026-11"}'
POST /mcp tools/call get_statement -> 401  WWW-Authenticate: Bearer resource_metadata="http://localhost:18080/.well-known/oauth-protected-resource/mcp", scope="ledgergate accounts:read"
GET http://localhost:18080/.well-known/oauth-protected-resource/mcp -> 200
GET http://localhost:8180/.well-known/oauth-authorization-server/realms/ledgergate -> 200
POST http://localhost:8180/realms/ledgergate/protocol/openid-connect/token -> 200
Signed in as dara with scope: ledgergate
POST /mcp tools/call get_statement -> 200
Result: {"account_id":"A-2006","month":"2026-11","currency":"GBP","transactions":[{"transaction_id":"T-10040","booked_on":"2026-11-01","description":"Train ticket","amount":"-18.60","currency":"GBP","balance_after":"481.40"},{"transaction_id":"T-10041","booked_on":"2026-11-02","description":"Restaurant","amount":"-42.75","currency":"GBP","balance_after":"438.65"},{"transaction_id":"T-10042","booked_on":"2026-11-03","description":"Phone bill","amount":"-24.99","currency":"GBP","balance_after":"413.66"},{"transaction_id":"T-10043","booked_on":"2026-11-04","description":"Bookshop","amount":"-15.50","currency":"GBP","balance_after":"398.16"}],"money_in":"0.00","money_out":"101.84"}
```

- Impact: a client granted only the base scope reads account data; scopes no longer limit what a client may read.
- Fix: `45181dc`: `get_statement` needs `accounts:read` (the scope map).
- Proof: `tests/test_scopes.py::test_a_token_without_the_tools_scope_gets_403_and_the_scope_it_needs[get_statement]` fails at `s14-start` (200 instead of 403) and passes after. After the fix, the helper is
  refused with `insufficient_scope` and steps up:

```
$ uv run python labs/s06/connect.py --scope ledgergate --tool get_statement --args '{"account_id": "A-2006", "month": "2026-11"}'
POST /mcp tools/call get_statement -> 401  WWW-Authenticate: Bearer resource_metadata="http://localhost:18080/.well-known/oauth-protected-resource/mcp", scope="ledgergate accounts:read"
GET http://localhost:18080/.well-known/oauth-protected-resource/mcp -> 200
GET http://localhost:8180/.well-known/oauth-authorization-server/realms/ledgergate -> 200
POST http://localhost:8180/realms/ledgergate/protocol/openid-connect/token -> 200
Signed in as dara with scope: ledgergate
POST /mcp tools/call get_statement -> 403  WWW-Authenticate: Bearer error="insufficient_scope", scope="ledgergate accounts:read", resource_metadata="http://localhost:18080/.well-known/oauth-protected-resource/mcp", error_description="This tool needs the scope accounts:read."
Step-up 1: the challenge names scope 'ledgergate accounts:read'; asking for the union 'ledgergate accounts:read'
POST http://localhost:8180/realms/ledgergate/protocol/openid-connect/token -> 200
Signed in as dara with scope: accounts:read ledgergate
POST /mcp tools/call get_statement -> 200
Result: {"account_id":"A-2006","month":"2026-11","currency":"GBP","transactions":[{"transaction_id":"T-10040","booked_on":"2026-11-01","description":"Train ticket","amount":"-18.60","currency":"GBP","balance_after":"481.40"},{"transaction_id":"T-10041","booked_on":"2026-11-02","description":"Restaurant","amount":"-42.75","currency":"GBP","balance_after":"438.65"},{"transaction_id":"T-10042","booked_on":"2026-11-03","description":"Phone bill","amount":"-24.99","currency":"GBP","balance_after":"413.66"},{"transaction_id":"T-10043","booked_on":"2026-11-04","description":"Bookshop","amount":"-15.50","currency":"GBP","balance_after":"398.16"}],"money_in":"0.00","money_out":"101.84"}
```

### F-3 A payment confirmation stays valid for a day

- Checklist item: 3.3 A confirmation is bound and expires quickly
- Severity: **Major**
- Evidence: the composed production configuration at `s14-start` (the overlay inherits it from `compose.yaml`):

```
$ docker compose -f compose.yaml -f compose.prod.yaml config | grep -E 'ALLOW_HTTP_FETCH|TTL_SECONDS'
      LEDGERGATE_ALLOW_HTTP_FETCH: "true"
      LEDGERGATE_REQUEST_STATE_TTL_SECONDS: "86400"
```

- Impact: a confirmation that leaks (a log, a shared screen, a proxy) can complete its payment for a whole day; it is
  still bound to Dara and to the request, and single-use, so the risk is limited, but lecture 3.6 keeps it short.
- Fix: `ce55363`: the override is gone (two minutes again), and production refuses a window over 300 seconds.
- Proof: `tests/test_deploy.py::test_no_compose_file_makes_a_confirmation_last_longer_than_five_minutes` and `test_production_refuses_a_long_confirmation_window` fail at `s14-start` and pass after.

### F-4 Production fetches payment requests over plain HTTP

- Checklist item: 10.1 Settings per environment; 8.2 Outbound calls limited
- Severity: **Major**
- Evidence: the same output as F-3: `LEDGERGATE_ALLOW_HTTP_FETCH: "true"` in the production configuration. It was
  not added by this release: the production overlay has inherited the lab's setting since Section 10.
- Impact: in production, `read_payment_request` would fetch a merchant's payment request over plain HTTP, so anyone
  on the path can change the amount or the payee before the customer is asked to confirm.
- Fix: `cf69c6b`: the overlay resets the setting, and production refuses to start with it.
- Proof: `tests/test_deploy.py::test_production_refuses_plain_http_fetches` and `test_the_production_overlay_takes_back_the_labs_plain_http_setting` fail at `s14-start` and pass after.

### F-5 The gateway's limits only count

- Checklist item: 11.1 Limits per user and per tool are enforced
- Severity: **Major**
- Evidence: the Section 11 suite through the gateway at `s14-start`; the limit tests fail:

```
$ (cd ci/contract-tests && python -m pytest -q -p no:cacheprovider --base-url http://localhost:18080 --sign-in s11)
....F.F.......                                                           [100%]
================================== FAILURES ===================================
_________________ test_one_user_is_limited_and_another_is_not _________________

chen = <httpx.Client object at 0x000001E05D5CBD90>
ada = <httpx.Client object at 0x000001E05D5C9D30>

    def test_one_user_is_limited_and_another_is_not(chen, ada):
        burst = [call_tool(chen, "get_branch_hours", {"branch": "LG-001"}) for _ in range(40)]
        limited = [r for r in burst if r.status_code == 429]
>       assert limited, statuses(burst)
E       AssertionError: [200, 200, 200, 200, 200, 200, ...]
E       assert []

s11\test_gateway.py:120: AssertionError
_____________________ test_the_payment_limit_is_per_tool ______________________

ada = <httpx.Client object at 0x000001E05D5C9D30>

    def test_the_payment_limit_is_per_tool(ada):
        # Ada names an unknown customer: each attempt is a tool error that moves no money, but it is a call.
        # Every request counts, including the first one LedgerGate answers with 403 until Ada's client asks for
        # the payment scope (Section 6), so the test calls until the gateway says no.
        attempts = []
        for _ in range(8):
            attempts.append(pay(ada, payment(customer_id="C-9999")))
            if attempts[-1].status_code == 429:
                break
        limited = attempts[-1]
>       assert limited.status_code == 429, statuses(attempts)
E       AssertionError: [200, 200, 200, 200, 200, 200, ...]
E       assert 200 == 429
E        +  where 200 = <Response [200 OK]>.status_code

s11\test_gateway.py:154: AssertionError
=========================== short test summary info ===========================
FAILED s11\test_gateway.py::test_one_user_is_limited_and_another_is_not - Ass...
FAILED s11\test_gateway.py::test_the_payment_limit_is_per_tool - AssertionErr...
2 failed, 12 passed in 88.24s (0:01:28)
```

- Impact: no limit protects the payment tool or the server from a runaway client; the load report's limits are
  not in force. The pipeline could not see it: its stack has no gateway.
- Fix: `09c2b22`: enforcement is the default again; shadow mode stays an operator's run-time switch.
- Proof: `tests/test_deploy.py::test_the_gateway_starts_with_its_limits_enforced` fails at `s14-start` and passes after; the grader's item 11.1 passes at `s14`.

### F-6 Refused tokens are written to the log

- Checklist item: 8.3 No output, log or trace shows a secret or a token
- Severity: **Major**
- Evidence: a bad token sent at `s14-start`, then the containers' logs:

```
$ curl -s -o /dev/null -w '%{http_code}\n' -X POST http://localhost:18080/mcp -H 'Authorization: Bearer not-a-token' && docker compose -f compose.yaml -f compose.gateway.yaml logs --no-log-prefix ledgergate ledgergate-b | grep not-a-token
401
Refused an access token: Not enough segments (token not-a-token)
```

- Impact: a token refused because it was sent to the wrong server (or expired a second ago) can still be valid
  elsewhere; everyone who can read the logs can replay it. Logs are kept longer and read more widely than tokens live.
- Fix: `60099f6`: the log line carries the reason only, as in Section 12.
- Proof: `tests/test_auth.py::test_a_refused_token_is_not_in_the_log` fails at `s14-start` and passes after.

### F-7 No threat-model entry for the new tool

- Checklist item: 8.1 The threat model covers what is new
- Severity: Minor
- Evidence: `git diff --stat s13 s14-start` lists no change to the threat model or the review notes for `get_statement`.
- Impact: none by itself; it is how F-1 and F-2 got through.
- Fix: condition 2 below.

## 5. Decision

**No-go for `s14-start`.** Two must-pass items are open (F-1, F-2).

**Go for the fixed build (`60099f6`)**, with conditions:

1. The fixes F-1 to F-6 ship together, and the pipeline is green on them (owner: the LedgerGate team, before release).
2. A threat-model entry for `get_statement`, and a rule that every new tool is added to the scope map with a test
   (owner: the team's security champion, within two weeks).
3. The load test is re-run with the limits enforced before the first busy day (owner: platform, within one week).

## 6. Residual risks and follow-ups

- The load report is from Section 11; it was not re-run for 1.0 (condition 3).
- The pipeline does not run the gateway or observability suites. A nightly job that does would have caught F-5.
- I did not test the cloud deployments of Section 10; the review covers the compose stacks only.

## 7. Grader output

Run on the finish tag `s14`, from the course's `contract-tests` folder, with `python s14/grade.py --repo ../repo-python`:
every item PASS, Part A 40/40, no must-pass item open. The captured run is `evidence/s14/python/17_grade_finish_items.txt`
in the course folder (captured after this file was written, so it cannot be pasted here).
