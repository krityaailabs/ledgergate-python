# Lab s05 worksheet

Reach LedgerGate through three clients, each registered a different way, and make the client refuse an
authorization response from the wrong authorization server.

1. Write the issuer check: the `TODO(lab s05)` in `issuer_problem` in `labs/s05/connect.py` (RFC 9207, the table
   in the lecture). Check it with `uv run pytest tests/test_labs.py -k s05`.
2. Start the stack (`docker compose up -d --build`; Keycloak needs 20 to 40 seconds the first time).
3. Run the helper once per route, then let it choose, then try the mix-up:

```
uv run python labs/s05/connect.py pre-registered
uv run python labs/s05/connect.py cimd
uv run python labs/s05/connect.py dcr
uv run python labs/s05/connect.py auto
uv run python labs/s05/connect.py pre-registered --mix-up
```

Write what you observe into `answers.json` (numbers as numbers, `true` without quotes, text in quotes).

| Key | What to write |
|---|---|
| `cimd_supported` | The value of `client_id_metadata_document_supported` that Keycloak advertises |
| `cimd_token_azp` | The `azp` of the token the `cimd` route got |
| `dcr_registration_status` | The HTTP status of the registration request in the `dcr` route |
| `auto_route` | The route `auto` chose |
| `mixup_response_iss` | The `iss` of the authorization response the `--mix-up` run refused |
