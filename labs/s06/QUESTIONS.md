# Lab s06 worksheet

Give LedgerGate per-tool scopes and make it answer only for the signed-in customer. At the start tag two things are
missing for one tool: `list_transactions` needs no scope and shows any customer's account.

1. Fix the two `TODO(lab s06)` places: add `list_transactions` to the scope map (`TOOL_SCOPES` in
   `src/ledgergate/auth.py`) and filter its answer by the signed-in customer (`src/ledgergate/tools/transactions.py`,
   as `get_account` does). Check it with `uv run pytest tests/test_labs.py -k s06`.
2. Start the stack (`docker compose up -d --build`; Keycloak needs 20 to 40 seconds the first time).
3. Run the helper. It starts with the scopes the 401 names, and steps up when a 403 asks for more:

```
uv run python labs/s06/connect.py --tool make_payment
uv run python labs/s06/connect.py --tool make_payment --replay-as ada
uv run python labs/s06/connect.py --tool make_payment --replay-without-scope
uv run python labs/s06/connect.py --tool list_transactions --args '{"account_id": "A-2001"}'
```

Write what you observe into `answers.json` (numbers as numbers, text in quotes).

| Key | What to write |
|---|---|
| `pay_403_status` | The HTTP status of the first `make_payment` call (first run) |
| `pay_403_scope` | The `scope` in that response's `WWW-Authenticate` header |
| `step_up_union` | The scopes the helper asks for in its step-up (first run) |
| `ada_replay_code` | The error code Ada gets when she sends Dara's confirmation |
| `ada_replay_message` | The message of that error |
| `no_scope_retry_status` | The HTTP status when Dara sends her confirmation with a token that lacks `payments:write` |
| `dara_a2001_transactions` | What `list_transactions` answers for `A-2001` as Dara, after your fix. Start at the word `Unknown`; leave out anything before it |
