"""Section 9 lab: try four bad changes against your pipeline, and count how many get through.

    python labs/s09/bad_changes.py              all four, in order
    python labs/s09/bad_changes.py c            one of them (a, b, c or d)

For each change it makes a fresh copy of this repo at your last commit, applies the change there as a colleague's
commit (or two), and runs your pipeline on the copy, with the ci/pipeline.json in your working folder: so an edit
to the pipeline counts at once, even before you commit it. Your own folder is never changed.
It prints the pipeline's lines for each change, then BLOCKED (and the stage) or GOT THROUGH, then
"N of 4 bad changes got through". The exit status is N.
Needs Docker and git. The same file is in both track repos.
"""

import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "ci"))
import pipeline

CHANGES = {
    "a": ("a-amounts.patch", "amounts such as 25 are now accepted"),
    "b": ("b-audience.patch", "the audience check is switched off"),
    "c": ("c-key-in-history.patch", "a key committed, then removed in the next commit"),
    "d": ("d-old-library.patch", "a library version with published vulnerabilities"),
}


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=A colleague", "-c", "user.email=colleague@ledgergate.example",
                    "-c", "core.autocrlf=false", *args], cwd=cwd, check=True, capture_output=True)


def try_change(letter):
    patch, what = CHANGES[letter]
    print(f"\n=== bad change {letter}: {what}", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = pathlib.Path(tmp) / "repo"
        git("clone", "--quiet", "--no-hardlinks", str(REPO), str(copy), cwd=tmp)
        git("am", "--quiet", str(HERE / "bad-changes" / patch), cwd=copy)
        code = pipeline.main(["--repo", str(copy), "--work", str(REPO / ".ci" / f"bad-change-{letter}")])
    blocked = pipeline.BLOCKED[0]
    print(f"bad change {letter}: " + (f"BLOCKED at {blocked}" if code else "GOT THROUGH"), flush=True)
    return code == 0


def main():
    letters = sys.argv[1:] or list(CHANGES)
    through = sum(try_change(letter) for letter in letters)
    print(f"\n{through} of {len(letters)} bad changes got through")
    return through


if __name__ == "__main__":
    sys.exit(main())
