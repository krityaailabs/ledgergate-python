# Lab s04 worksheet

Make LedgerGate refuse tokens issued for another server: add the audience check (the `TODO(lab s04)` in
`src/ledgergate/auth.py`). Then rebuild and start the stack (`docker compose up -d --build`), get two tokens
for Dara with `labs/s04/get_token.py` (one for LedgerGate, one with the scope `rewards`), and send
`labs/s01/requests/tools-list.json` with each, as the handout shows. Write what you observe into
`answers.json` (numbers as numbers, text in quotes).

| Key | What to write |
|---|---|
| `metadata_authorization_server` | The one entry of `authorization_servers` in LedgerGate's metadata document |
| `ledgergate_token_status` | The HTTP status of `tools/list` with the LedgerGate token |
| `rewards_token_status` | The HTTP status of `tools/list` with the Rewards token |
| `rewards_token_error` | The `error` value in the `WWW-Authenticate` header of that reply |
