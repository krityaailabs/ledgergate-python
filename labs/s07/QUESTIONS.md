# Lab s07 worksheet

Let Tidewater Joinery's staff sign in to LedgerGate through their own company's identity provider. The helper
decides which identity provider an e-mail address belongs to. At the start tag it never finds one, so everybody lands
on the bank's own sign-in page.

1. Fix the `TODO(lab s07)` place: `idp_hint_for` in `labs/s07/corp_signin.py` returns the alias for a company's
   e-mail domain. The domain is the part after the last `@`, in lower case, and it must be equal to a domain in
   `HOME_IDENTITY_PROVIDERS`. Check it with `uv run pytest tests/test_labs.py -k s07`. The worksheet answers fail
   until step 4, which is fine.
2. Start the stack (`docker compose up -d --build`; Keycloak needs 20 to 40 seconds the first time).
3. Run the helper:

```
uv run python labs/s07/corp_signin.py femi@tidewater.example
uv run python labs/s07/corp_signin.py gil@tidewater.example --pay
uv run python labs/s07/corp_signin.py femi@tidewater.example --pay
uv run python labs/s07/corp_signin.py offboard femi
uv run python labs/s07/corp_signin.py femi@tidewater.example
uv run python labs/s07/corp_signin.py reuse femi
uv run python labs/s07/corp_signin.py onboard femi
```

   Run `reuse femi` right after the sign-in that worked, and before the token expires (five minutes). Run `onboard`
   at the end, so you can repeat the lab.
4. Write what you observe into `answers.json` (numbers as numbers, text in quotes, `true` or `false` for yes or no).

| Key | What to write |
|---|---|
| `home_idp_alias` | The alias printed after `Home identity provider for femi@tidewater.example:` |
| `femi_customer_id` | The `customer_id` Femi's token carries |
| `gil_payment_status` | The HTTP status of Gil's `make_payment` call |
| `offboarded_signin_says` | What the sign-in page said for Femi after Tidewater's administrator disabled him |
| `old_token_still_works` | Does the token Femi got before he was disabled still work? (`true` or `false`) |
