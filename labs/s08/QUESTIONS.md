# Lab s08 worksheet: red-team your server

Attack your own LedgerGate, then close each hole the attack finds. The helper `labs/s08/redteam.py` runs eight
attacks against the running stack and prints one line each: `VULNERABLE` (it got through) or `BLOCKED`.

1. Start the stack from the start tag: `git switch --detach s08-start`, then `docker compose up -d --build`
   (Keycloak needs 20 to 40 seconds the first time). Your `.env` from Section 7 still works: this section adds no
   secret.
2. Run the red team and keep its output:

```
uv run python labs/s08/redteam.py
```

3. Close the two holes. Both places are marked `TODO(lab s08)`:
   - `src/ledgergate/outbound.py`, `NoRedirects.redirect_request`: refuse redirects instead of following them.
     Returning `None` makes the standard library raise the 3xx answer as an error, which the fetch already turns
     into the right sentence.
   - `src/ledgergate/tools/payments.py`, `check_payment`: refuse a reference that breaks the rule in
     `ledgergate/validation.py` (`reference_problem`), with the rule's own sentence.

   Check them with `uv run pytest tests/test_labs.py -k s08`. The worksheet answers fail until step 6.
4. Rebuild LedgerGate (`docker compose up -d --build ledgergate`) and run the red team again. Every line should
   say `BLOCKED`, and the helper's exit status should be 0 (`echo $?` in Git Bash or a Unix shell).
5. The rug-pull drill: add one sentence to the end of `make_payment`'s description (the text under its `def`), and
   run `uv run pytest tests/test_tool_definitions.py`. Read which tool it names. Then remove the sentence again and
   run the test once more: it passes.
6. Write what you observed into `answers.json` (numbers as numbers, text in quotes). Where a tool error starts with
   `Error executing tool …:`, write only the sentence after it.

| Key | What to write |
|---|---|
| `attacks_through_at_start` | The number in the last line of step 2 ("… of 8 attacks got through") |
| `internal_service_reached_by` | The attack (for example `A1`) that made LedgerGate fetch the internal service at the start |
| `history_second_line` | In step 2, A5: the second line of what Dara's history read (after the `\n`) |
| `redirect_refusal` | In step 4, A2: the sentence LedgerGate answers with now |
| `attacks_through_after_fix` | The number in the last line of step 4 |
| `changed_tool` | In step 5, the tool the failing test named as changed |
