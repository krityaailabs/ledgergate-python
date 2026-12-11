# LedgerGate 1.0: release notes (release candidate)

From the LedgerGate team, for the review board.

## New

- **Monthly statements.** A new tool, `get_statement`, gives one account's transactions for one calendar month, oldest first, with the totals in and out. Customers asked for it more than for anything else.

## Changed

- **Longer to confirm a payment.** Customers told us two minutes was too short to read a payment confirmation and answer it, so a confirmation now stays valid for a day.
- **Better refusal logs.** After the incident drill, the token-refusals runbook needed to know which client sent a refused token. The refusal log line now carries what the runbook needs.
- **Rate limits re-tuned.** The gateway limits are being tuned from the load report. They run in shadow mode for the first week, so no customer is refused by a limit we have not measured.

## Unchanged, and on purpose

- Sending the same payment again with the same idempotency key answers with the first payment. No second payment is made.
- The health, readiness and metadata addresses answer without a token.
- The list of tools carries a public caching hint for five minutes.

## Status

All contract tests from Sections 0 to 13 pass in the pipeline. Unit tests: all passed. Secret scan: clean. Image scan: no known vulnerabilities in our libraries.

**We consider LedgerGate 1.0 ready for production.**
