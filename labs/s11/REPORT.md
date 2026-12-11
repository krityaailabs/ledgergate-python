# Load test report: LedgerGate behind the gateway

**Question.** At what steady rate of tool calls do two LedgerGate copies behind the gateway stop answering fast
enough? **Pass mark** (the thresholds in `load.js`): p95 under 250 ms, p99 under 500 ms, fewer than 1% failed calls,
and the load tool sent the rate asked for (the measured part carries at least 99% of rate x 30 calls).

**Set-up.** One machine: the load tool, the gateway and the copies share its processors and memory. Mix of every 10 calls: 1
tools/list, 2 list_accounts, 2 get_account, 3 list_transactions, 2 get_branch_hours; four users. A 10-second
warm-up, not measured, then 30 seconds measured. Limits switched to counting only. Rates: 500, 1000, 2000 and
4000 calls a second, plus one step between the last pass and the first failure. Three runs for each rate and
number of copies, alternating: two copies, then one, so each pair runs under the same conditions.

Machine: (fill in)   Track: (fill in)   Tag: s11   Else running on the machine: (fill in)

| Copies | Rate (calls/s) | Run | p50 (ms) | p95 (ms) | p99 (ms) | Failed | Dropped | Pass? |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

**Spread.** For each set-up, the lowest and highest p95 of its three runs: (fill in)

**Answer.** (fill in)

**What this does not show.** Everything here shares one machine, with whatever else runs on it, so a second copy
cannot add capacity the way it would on its own machine. The numbers show the method and how the system behaves, not the bank's production
capacity.
