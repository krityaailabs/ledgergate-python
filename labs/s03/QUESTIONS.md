# Lab s03 worksheet

Make the payment confirmation single-use (the `TODO(lab s03)` in `src/ledgergate/tools/payments.py`).
Then restart the server, run the requests in `labs/s03/requests/` as the handout shows, and write what you
observe into `answers.json` (numbers as numbers, text in quotes).

| Key | What to write |
|---|---|
| `payment_status` | The status after you confirm `pay-0001-lab` (`pay-confirm.json` with your requestState) |
| `a2006_balance_after` | balance_after in that same reply |
| `second_use_error_code` | The error code when you send `pay-confirm.json` again, unchanged |
