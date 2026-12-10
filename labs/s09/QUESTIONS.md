# Lab s09 worksheet: try four bad changes against your pipeline

A pipeline is only as good as the bad changes it stops. The helper `labs/s09/bad_changes.py` makes a fresh copy of
this repo, adds one bad change to it as a colleague's commit, and runs your pipeline (`ci/pipeline.py`) on the copy.
It does that for four changes and prints, for each one, `BLOCKED at <stage>` or `GOT THROUGH`.
It copies your last commit, but uses the `ci/` folder of your working folder, so a pipeline edit counts before you
commit it; commit any other change first.

| Change | What the colleague did |
|---|---|
| a | amounts such as `25` (no pence) are now accepted |
| b | the audience check on the access token is switched off |
| c | a key committed in one commit, then removed in the next |
| d | a library pinned to a version with published vulnerabilities |

You need Docker and git. Your own LedgerGate stack must be down (`docker compose down`): the pipeline starts its
own on the same ports. Each run takes several minutes; changes that get through run every stage.

1. Start from the start tag: `git switch --detach s09-start`.
2. Run the pipeline once on your own code, and keep its output:

```
uv run python ci/pipeline.py
```

   The last line should say `every gate passed`.
3. Try the four bad changes, and keep the output:

```
uv run python labs/s09/bad_changes.py
```

4. Close the two holes. Both are in `ci/pipeline.json`, and both stages say `TODO(lab s09)` in their `about`:
   - `deps`: the stage only reports. Make it a gate (`"gate": true`), and change its `about` back to say so.
   - `secrets`: the scan reads only the latest commit (`--log-opts=-1`). Remove that argument, so it reads every
     commit, and fix the `about`. The hosted twin of this stage needs the whole history too: in
     `.github/workflows/ci.yml`, give the `secrets` job's checkout `fetch-depth: 0`.

   Check them with `uv run pytest tests/test_labs.py -k s09`. The worksheet answers fail until step 6.
5. Run the bad changes again (step 3). Every change should be blocked, and the helper's exit status should be 0
   (`echo $?` in Git Bash or a Unix shell).
6. Write what you observed into `answers.json` (numbers as numbers, text in quotes).

| Key | What to write |
|---|---|
| `through_at_start` | The number in the last line of step 3 ("… of 4 bad changes got through") |
| `amounts_blocked_at` | In step 3, the stage that blocked change a |
| `audience_blocked_at` | In step 3, the stage that blocked change b |
| `key_blocked_at_after_fix` | In step 5, the stage that blocked change c |
| `library_blocked_at_after_fix` | In step 5, the stage that blocked change d |
| `through_after_fix` | The number in the last line of step 5 |
