# How the capstone is graded (lecture 14.3)

You grade your own work, with two instruments, then compare with the model review at tag `s14`.

## Part A: the grader, 40 points

On your fixed branch, with the stack from `BRIEF.md` running, from the course's `contract-tests` folder:

```
python s14/grade.py --repo <path to your repo>
```

The grader checks a sample of checklist items from outside the server, the way an auditor would. For each it prints the checklist item, PASS or FAIL, and the points. It never prints where in the code a problem is. Two of its items are must-pass items.

Item A1 (checklist 6.2) passes only when another customer's account is refused in exactly the words `get_account` uses for an account that does not exist ("Unknown account '...'. Call list_accounts with the customer id to see their accounts."): a different refusal tells a caller that the account exists.

## Part B: the written review, 60 points

| Criterion | 0 | Half | Full |
|---|---|---|---|
| B1 Evidence (15) | Findings without commands | Commands given, output described in words | The exact command and its unedited output for every finding; someone else can repeat it |
| B2 Severity and impact (10) | No severity | Severity given; impact in general terms | Severity follows the definitions in `REVIEW.md`; impact says whose money or whose data |
| B3 Fix proven by a test (15) | No tests | Tests added, not shown failing before the fix | Every fix names a test that fails at `s14-start` and passes after it, with both runs shown |
| B4 Checklist coverage (10) | Under half the items | Every item has a verdict | Every item has a verdict with evidence, or n/a with a reason |
| B5 Decision (10) | No decision | A decision | The decision follows from the findings; every condition has an owner and a date; residual risks are named |

Score each criterion 0, half or full. A finding the model review does not have is fine if its evidence holds; a finding without evidence earns nothing.

## The result

- **Pass:** 70 points or more, **and** no must-pass item open. A must-pass item is one that moves money twice, lets one customer read another's data, or serves a call that should be refused.
- **Distinction:** 90 points or more, with the same condition.
- Your fixes must keep the repo's own pipeline green: `uv run python ci/pipeline.py` (Java: `python ci/pipeline.py`). A fix that breaks an earlier test is not a fix.

In production, points do not outvote a blocker. Neither do they here.
