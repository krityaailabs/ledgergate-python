# Capstone brief: the LedgerGate 1.0 release review

## The situation

LedgerGate 1.0 is due to go live for the bank's customers. The team has handed over a release candidate: this tag, `s14-start`. Its release notes (`RELEASE_NOTES.md`) say it is ready, and the repo's own pipeline is green.

The bank's review board will not let a server that moves money go live on the team's word. You are the reviewing architect. Your job is to decide whether it goes live, and to prove your decision.

## What you hand in

1. **`capstone/REVIEW.md`**, filled in from the template in this folder: what you reviewed, how, every checklist item with its verdict and evidence, your findings, and your decision (go, no-go, or go with conditions).
2. **A fix for every finding you mark Blocker or Major**, one commit each, on your own branch. Each fix comes with a test that fails on the release candidate and passes after your fix.
3. **The grader's output** (`contract-tests/s14/grade.py`), pasted at the end of your review, run on your fixed branch.

## The rules

- Start from the tag on your own branch: `git switch -c review s14-start`.
- Use only what the course taught: the contract tests, curl, the Inspector, the observability stack, the composed configuration, `git diff`, the code.
- Every finding needs evidence: the exact command and its unedited output. A finding without evidence scores nothing.
- Do not read `contract-tests/s14/` or the tag `s14` until you have written your review. They are the answers.
- After your fixes, the repo's own pipeline must still pass: `uv run python ci/pipeline.py` (Java: `python ci/pipeline.py`).
- Suggested time: one working day.

## Start the stack

```
git switch -c review s14-start
cp .env.example .env            # only if you have no .env yet (a fresh clone)
docker compose -f compose.yaml -f compose.gateway.yaml up -d --build
```

The gateway listens on port 8080 and the two LedgerGate copies behind it publish no port. For traces and metrics, add `-f compose.observability.yaml`.

## How it is graded

Lecture 14.3. In short: 40 points from the grader, 60 from the rubric in `GRADING.md`, scored against the model review at tag `s14`. You pass with 70 points **and** no must-pass item open: a payment that moves money twice, one customer reading another's data, or a call that should be refused being served.
