# Runbook: TokenRefusalsHigh

## What fired
LedgerGate refused more than one token every ten seconds, for one reason, for a minute (`observability/alerts.yml`).
Requests with no token at all (reason `missing`) are left out: every client's first request in a sign-in gets one.

## What it means for clients
Clients that were signed in are turned away: their assistants stop working although LedgerGate itself is up and its
health check is green. No tool runs, so no tool alert can see it.

## How bad
TODO(lab s13): see labs/s13/QUESTIONS.md, step 3.

## Look first
TODO(lab s13): see labs/s13/QUESTIONS.md, step 3.

## Safe actions
TODO(lab s13): see labs/s13/QUESTIONS.md, step 3.

## Never
TODO(lab s13): see labs/s13/QUESTIONS.md, step 3.

## Who to tell
TODO(lab s13): see labs/s13/QUESTIONS.md, step 3.

## Owner and last checked
LedgerGate operations team. Last checked: 2026-12-11 (Section 13 drill).
