# Production-readiness checklist (lecture 14.2)

One group of items per section, along the request path. For every item write the check you ran, the evidence it produced (a file or the pasted output), and a verdict: **pass**, **fail**, or **n/a** with a reason. A tick from memory or from the release notes is not a pass. Items marked **(must-pass)** decide the result on their own (lecture 14.3).

| # | Item | Taught in | Check I ran | Evidence | Verdict |
|---|---|---|---|---|---|
| **1** | **The protocol** | | | | |
| 1.1 | `server/discover` answers, with the protocol version | 1.3 | | | |
| 1.2 | The mirrored headers must match the body; a mismatch is refused | 1.4 | | | |
| 1.3 | Caching hints fit the data: nothing about one customer is marked public | 1.5 | | | |
| **2–3** | **The tools** | | | | |
| 2.1 | Results are typed, with an output schema | 2.5 | | | |
| 2.2 | Errors say what to do next | 2.6 | | | |
| 2.3 | Long lists come in pages | 2.7 | | | |
| 3.1 | Risky tools carry the right hints | 3.5 | | | |
| 3.2 | A payment moves money once per idempotency key **(must-pass)** | 3.4 | | | |
| 3.3 | A confirmation is bound to the caller and the request, and expires quickly | 3.6 | | | |
| 3.4 | A confirmation works once **(must-pass)** | 3.7 | | | |
| **4–5** | **The front door** | | | | |
| 4.1 | Every call needs a token | 4.6 | | | |
| 4.2 | The token was issued for this server (audience) **(must-pass)** | 4.5 | | | |
| 4.3 | A call without a token gets a challenge that points to the metadata | 4.7 | | | |
| 5.1 | Only the registration routes the bank has chosen | 5.6 | | | |
| **6** | **Inside the server** | | | | |
| 6.1 | A scope for each tool **(must-pass)** | 6.4 | | | |
| 6.2 | Each customer sees only their own data **(must-pass)** | 6.6 | | | |
| 6.3 | The user's token is never passed on to another service | 6.7 | | | |
| **7** | **The company** | | | | |
| 7.1 | Staff sign in through the corporate identity provider | 7.6 | | | |
| 7.2 | Machine clients have their own identity and only the scopes they need | 7.5 | | | |
| **8** | **The attacker's view** | | | | |
| 8.1 | The threat model covers what is new in this release | 8.1 | | | |
| 8.2 | Inputs are checked; outbound calls are limited | 8.7 | | | |
| 8.3 | No output, log or trace shows a secret, a token or an internal detail | 8.5 | | | |
| 8.4 | Dependencies and images are pinned; tool definitions match the reviewed lock | 8.2, 8.4 | | | |
| **9** | **The belt** | | | | |
| 9.1 | The tests that must fail do fail | 9.6 | | | |
| 9.2 | The pipeline stops a broken or insecure build | 9.7 | | | |
| **10** | **Deployment** | | | | |
| 10.1 | Settings and secrets are kept per environment; production refuses unsafe ones | 10.2 | | | |
| 10.2 | Health and readiness tell the truth; shutdown drains calls in flight | 10.3 | | | |
| **11** | **The gateway** | | | | |
| 11.1 | Limits per user and per tool are enforced | 11.3 | | | |
| 11.2 | The gateway caches only what the server marks public | 11.4 | | | |
| 11.3 | A load report exists for this release | 11.5 | | | |
| **12** | **The dashboard** | | | | |
| 12.1 | A trace for every tool call | 12.5 | | | |
| 12.2 | Metrics that matter, with bounded labels | 12.7 | | | |
| 12.3 | An audit record for every action that moves money or reads customer data | 12.3 | | | |
| 12.4 | Alerts reach a person and name a runbook | 12.4 | | | |
| **13** | **On call** | | | | |
| 13.1 | Service levels written down | 13.1 | | | |
| 13.2 | A runbook for every alert | 13.2 | | | |
| 13.3 | A rule for changing a tool without breaking clients | 13.3 | | | |
| 13.4 | Someone follows the specification as it changes | 13.5 | | | |
