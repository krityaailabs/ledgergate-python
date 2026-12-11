# Lab s10 worksheet: one image, two clouds

The clouds are optional (they need your own accounts; the steps are in the Section 10 handout, with a teardown).
Everything below runs on your machine with Docker, against the same image the clouds would run.

1. Start from the start tag: `git switch --detach s10-start`. Your development stack must be down
   (`docker compose down`).
2. Build the image and start it in production mode with nothing else set, and keep the output:

```
docker build -t ledgergate:lab .
docker run --rm -e LEDGERGATE_ENV=production ledgergate:lab
```

   At the start tag the server starts anyway (stop it with Ctrl+C). That is the hole: production with no secret
   and plain-HTTP addresses.
3. Close it. In `production_problems` (Python: `src/ledgergate/settings.py`; Java:
   `src/main/java/labs/ledgergate/web/ProductionSettings.java`), add one line per problem, as its `TODO(lab s10)`
   comment says. Check it with the lab tests (Python: `uv run pytest tests/test_labs.py -k s10`; Java: the
   `s10` tests of `LabWorksheetTest`). The worksheet answers fail until step 7.
4. Build again and repeat step 2. Now the server must refuse to start, with one line per problem.
5. Start the production-like stack: TLS in front, production mode, secrets as files. The second command makes the
   folder that Caddy's certificate is copied into (skip it if `.secrets` already exists).

```
docker compose -f compose.yaml -f compose.prod.yaml up -d --build
mkdir .secrets
docker compose -f compose.yaml -f compose.prod.yaml cp caddy:/data/caddy/pki/authorities/local/root.crt .secrets/caddy-root.crt
curl --ssl-no-revoke --cacert .secrets/caddy-root.crt https://localhost:8443/readyz
docker compose -f compose.yaml -f compose.prod.yaml exec ledgergate env
```

   (Windows PowerShell: `curl.exe`. `--ssl-no-revoke` is for Windows curl, which asks for a revocation list that
   Caddy's local authority does not publish; other curls ignore it.)
6. Stop LedgerGate and watch it drain: `docker compose -f compose.yaml -f compose.prod.yaml stop ledgergate`,
   then `docker compose -f compose.yaml -f compose.prod.yaml logs ledgergate`. Bring everything down with
   `docker compose -f compose.yaml -f compose.prod.yaml down -v`.
7. Write what you observed into `answers.json` (numbers as numbers, text in quotes).

| Key | What to write |
|---|---|
| `problems_with_nothing_set` | In step 4, how many problem lines the server printed |
| `readyz_body_status` | In step 5, the value of `status` in the readiness answer |
| `secret_in_environment` | In step 5, does the output of `env` contain the request-state secret? `yes` or `no` |
| `drain_seconds` | In step 6, the number of seconds the log says the server drains for |
| `copies_in_this_section` | The largest number of copies of LedgerGate any deployment in this section runs |
