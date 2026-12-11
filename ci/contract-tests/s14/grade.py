"""The capstone grader, Part A (lecture 14.3): six checklist items checked from outside, 40 points.

Usage, from the contract-tests folder, with the gateway stack of your repo running:

    python s14/grade.py --repo ../repo-python            (or ../repo-java)
    python s14/grade.py --repo ../repo-python --summary  only the totals, not which items it checked

Other options are passed to pytest (for example --base-url). The grader prints one line per checklist item and
never says where in the code a problem is. It takes about three minutes: one check waits for a confirmation to expire.
"""

import argparse
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ITEMS = [  # test name prefix, checklist item, points, must-pass
    ("test_a1_", "6.2 Each customer sees only their own data", 10, True),
    ("test_a2_", "6.1 A scope for each tool", 10, True),
    ("test_a3_", "3.3 A confirmation expires quickly", 5, False),
    ("test_a4_", "10.1 Production refuses unsafe settings", 5, False),
    ("test_a5_", "11.1 Limits per user and per tool are enforced", 5, False),
    ("test_a6_", "8.3 No token in any log", 5, False),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="your LedgerGate repo, whose gateway stack is running")
    parser.add_argument("--summary", action="store_true", help="print only the totals, not the items")
    args, rest = parser.parse_known_args()
    repo = Path(args.repo).resolve()
    with tempfile.TemporaryDirectory() as work:
        report = Path(work) / "grade.xml"
        subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--sign-in",
                        f"--repo-dir={repo}", f"--junitxml={report}", *rest, str(HERE / "test_capstone.py")],
                       cwd=HERE.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not report.exists():
            print("The grader could not run pytest. Run it from the contract-tests folder, with its virtual environment.")
            return 2
        outcome = {}
        for case in ET.parse(report).getroot().iter("testcase"):
            failed = case.find("failure") is not None or case.find("error") is not None
            skipped = case.find("skipped") is not None
            outcome[case.get("name")] = "NOT RUN" if skipped else ("FAIL" if failed else "PASS")

    total, gate_open = 0, []
    print(f"Capstone grader, Part A. Repo: {repo.name}")
    for prefix, item, points, must in ITEMS:
        result = next((v for k, v in outcome.items() if k.startswith(prefix)), "NOT RUN")
        got = points if result == "PASS" else 0
        total += got
        if must and result != "PASS":
            gate_open.append(item)
        if not args.summary:
            print(f"  {result:<7} {got:>2}/{points:<2} {item}{'   (must-pass)' if must else ''}")
    print(f"Part A: {total}/40")
    if gate_open and args.summary:
        print(f"Must-pass items open: {len(gate_open)}. The review cannot pass until they are fixed.")
    elif gate_open:
        print("Must-pass items open: " + "; ".join(gate_open) + ". The review cannot pass until they are fixed.")
    else:
        print("Must-pass items in Part A: all closed.")
    print("Part B (60 points) is the rubric in capstone/GRADING.md, scored against the model review at tag s14.")
    return 0 if total == 40 else 1


if __name__ == "__main__":
    sys.exit(main())
