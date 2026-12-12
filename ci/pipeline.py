"""LedgerGate's pipeline: the same stages, run the same way, on your machine and on the hosted runner.

    python ci/pipeline.py                      every stage of the "push" profile, in order
    python ci/pipeline.py --profile nightly    the push stages, then the slow ones (mutants, image report)
    python ci/pipeline.py --stage secrets      one stage only (the hosted workflow runs one per job)
    python ci/pipeline.py --list               the stages and what each one runs

The stages are in ci/pipeline.json, the one place they are written down. Every tool runs in a pinned container
image, except the contract tests (pinned packages in a virtual environment) and uv on the Python track.
A stage with "gate": true stops the run when it fails; a stage with "gate": false is a report: its failure is
printed and the run goes on. Each stage's full output goes to .ci/logs/<stage>.log.
Exit status: 0 when every gate passed, 1 when one failed, 2 when the pipeline itself is misconfigured.

This file is the same in both track repos; ci/pipeline.json says what differs. Standard library only.
"""

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

CI = pathlib.Path(__file__).resolve().parent
BLOCKED = [None]          # after main(): the stage that stopped the run, or None


def load(config_path):
    config = json.loads(pathlib.Path(config_path).read_text(encoding="utf-8"))
    names = [stage["name"] for stage in config["stages"]]
    if len(names) != len(set(names)):
        raise SystemExit("pipeline.json: two stages have the same name")
    return config


class Run:
    def __init__(self, config, repo, port, work=None):
        self.config, self.repo, self.port = config, pathlib.Path(repo).resolve(), port
        self.work = pathlib.Path(work).resolve() if work else self.repo / ".ci"
        (self.work / "logs").mkdir(parents=True, exist_ok=True)
        track = config["track"]
        self.values = {"repo": str(self.repo), "ci": str(CI), "work": str(self.work), "port": str(port),
                       "image": f"ledgergate-{track}:ci", "project": f"lgci-{track}",
                       "contract_tests": str(CI / "contract-tests"), "python": sys.executable}

    def fill(self, text):
        return re.sub(r"\{(\w+)\}", lambda m: self.values.get(m.group(1), m.group(0)), text)

    def argv(self, step):
        out = []
        for item in step:
            if item == "{contract_folders}":
                out += sorted(p.name for p in (CI / "contract-tests").glob("s[0-9][0-9]") if p.is_dir())
                out += ["final"] if (CI / "contract-tests" / "final").is_dir() else []     # the final-pass checks
            else:
                out.append(self.fill(item))
        return out

    def env(self):
        env = dict(os.environ, LEDGERGATE_PORT=str(self.port), COMPOSE_PROJECT_NAME=self.values["project"],
                   LEDGERGATE_URL=f"http://localhost:{self.port}", MSYS_NO_PATHCONV="1")
        env.pop("VIRTUAL_ENV", None)
        return env

    def do(self, step, log):
        """Run one step; return None when it passed, or a one-line reason when it failed."""
        if isinstance(step, dict) and "mutants" in step:
            return self.mutants(step, log)
        if isinstance(step, list) or "run" in step:
            cmd = self.argv(step if isinstance(step, list) else step["run"])
            ok = [0] if isinstance(step, list) else step.get("ok", [0])
            cwd = self.repo if isinstance(step, list) else pathlib.Path(self.fill(step.get("cwd", "{repo}")))
            log.write(f"\n$ {' '.join(cmd)}\n"); log.flush()
            start = log.tell()
            try:
                code = subprocess.call(cmd, cwd=cwd, env=self.env(), stdout=log, stderr=subprocess.STDOUT)
            except FileNotFoundError:
                return f"{cmd[0]}: command not found"
            if code in ok:
                return None
            log.flush()
            with open(log.name, encoding="utf-8", errors="replace") as written:   # this step's output only
                written.seek(start)
                failing = failed_tests(written.read())
            more = " ..." if len(failing) > 3 else ""
            tests = f"; failing tests: {', '.join(failing[:3])}{more}" if failing else ""
            return f"{' '.join(cmd[:4])} ... exited {code}{tests}"
        if "vulnerable" in step:
            return self.vulnerable(step, log)
        if "wait" in step:
            url, deadline = self.fill(step["wait"]), time.monotonic() + step.get("seconds", 120)
            log.write(f"\n(waiting for {url})\n"); log.flush()
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(url, timeout=3):
                        return None
                except OSError:
                    time.sleep(2)
            return f"{url} did not answer in {step.get('seconds', 120)} s"
        if "venv" in step:        # a virtual environment with pinned packages, made once and then reused
            where = self.work / "venv"
            python = where / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not python.exists():
                for cmd in ([sys.executable, "-m", "venv", str(where)],
                            [str(python), "-m", "pip", "install", "-q", "-r", self.fill(step["venv"])]):
                    log.write(f"\n$ {' '.join(cmd)}\n"); log.flush()
                    if subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT) != 0:
                        shutil.rmtree(where, ignore_errors=True)
                        return "could not make the contract tests' virtual environment"
            self.values["python"] = str(python)
            return None
        raise SystemExit(f"pipeline.json: unknown step {step!r}")

    def vulnerable(self, step, log):
        """Read the scanner's JSON report; fail when a package of the named ecosystems has a known vulnerability."""
        path = pathlib.Path(self.fill(step["vulnerable"]))
        if not path.is_file():
            return f"the scanner wrote no report ({path.name}): see the log"
        report = json.loads(path.read_text(encoding="utf-8"))
        wanted = step.get("ecosystems")           # e.g. ["PyPI"]; leave out for every ecosystem
        found = []
        for result in report.get("results") or []:
            for entry in result.get("packages") or []:
                package = entry["package"]
                if entry.get("vulnerabilities") and (wanted is None or package["ecosystem"] in wanted):
                    ids = sorted({v["id"] for v in entry["vulnerabilities"]})
                    found.append(f"{package['name']} {package['version']} ({package['ecosystem']}): {', '.join(ids)}")
        log.write("\n" + ("\n".join(found) if found else "no known vulnerabilities") + "\n")
        for line in found[:5]:
            print("    " + line, flush=True)
        return f"{len(found)} package(s) with known vulnerabilities" if found else None

    def mutants(self, step, log):
        """Break each check once, in a copy of the repo; the tests must fail every time."""
        survivors = []
        control = {"id": "M0", "check": "control, nothing changed", "file": None}   # the tests must pass first
        for mutant in [control, *json.loads(pathlib.Path(self.fill(step["mutants"])).read_text(encoding="utf-8"))]:
            with tempfile.TemporaryDirectory() as tmp:
                copy = pathlib.Path(tmp) / "repo"
                shutil.copytree(self.repo, copy, ignore=shutil.ignore_patterns(".git", ".ci", ".venv", "target"))
                if mutant["file"]:
                    source = copy / mutant["file"]
                    text = source.read_text(encoding="utf-8")
                    if text.count(mutant["find"]) != 1:
                        return f"mutant {mutant['id']}: its line is not in {mutant['file']} exactly once (update it)"
                    source.write_text(text.replace(mutant["find"], mutant["replace"]), encoding="utf-8")
                cmd = [part.replace("{copy}", str(copy)) for part in self.argv(step["run"])]
                log.write(f"\n=== {mutant['id']} {mutant['check']}\n$ {' '.join(cmd)}\n"); log.flush()
                out = subprocess.run(cmd, cwd=copy, env=self.env(), capture_output=True, text=True, check=False,
                                     encoding="utf-8", errors="replace")
                log.write(out.stdout + out.stderr)
                if mutant["id"] == "M0":
                    if out.returncode != 0:
                        return "the tests fail with nothing changed: fix them before counting mutants"
                    print("    M0 control, nothing changed: the tests pass", flush=True)
                    continue
                caught = failed_tests(out.stdout + out.stderr)
                if out.returncode != 0 and caught:
                    verdict = f"caught by {', '.join(caught[:2])}"
                else:   # the tests passed, or the build broke before any test failed: no test noticed
                    verdict = "SURVIVED" if out.returncode == 0 else "NOT CAUGHT: the build failed before a test did"
                    survivors.append(mutant["id"])
                print(f"    {mutant['id']} {mutant['check']}: {verdict}", flush=True)
        return f"{len(survivors)} mutant(s) not caught by a test: {', '.join(survivors)}" if survivors else None

    def stage(self, stage):
        started = time.monotonic()
        with open(self.work / "logs" / f"{stage['name']}.log", "w", encoding="utf-8", errors="replace") as log:
            reason = None
            for number, step in enumerate(stage.get("steps", []), 1):
                reason = self.do(step, log)
                if reason:
                    reason = f"step {number}: {reason}"
                    break
            for step in stage.get("finally", []):
                self.do(step, log)
        return reason, time.monotonic() - started


def failed_tests(output):
    """The names of the failing tests in pytest or Maven Surefire output (Docker may put a prefix on each line)."""
    names = re.findall(r"FAILED \S*::(\S+)", output)                                  # pytest
    names += re.findall(r"\[ERROR\]\s+\w+\.(\w+):\d+", output)                           # Surefire failures
    names += re.findall(r"\[ERROR\]\s+\w+\.(\w+)\s+(?:»|--)", output)                     # Surefire errors
    return list(dict.fromkeys(names))


def main(argv=None):
    parser = argparse.ArgumentParser(description="LedgerGate's pipeline (see the top of ci/pipeline.py)")
    parser.add_argument("--profile", default="push")
    parser.add_argument("--stage", action="append", help="run only this stage (repeatable)")
    parser.add_argument("--repo", default=str(CI.parent), help="the repo to check (default: this one)")
    parser.add_argument("--config", default=str(CI / "pipeline.json"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("LEDGERGATE_PORT", "8080")))
    parser.add_argument("--work", help="where logs and scan files go (default: .ci in the repo)")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    config = load(args.config)
    if args.list:
        for stage in config["stages"]:
            kind = "gate  " if stage["gate"] else "report"
            print(f"{stage['name']:12} {kind} profiles: {', '.join(stage['profiles']):14} {stage['about']}")
        return 0
    wanted = [s for s in config["stages"]
              if (s["name"] in args.stage if args.stage else args.profile in s["profiles"])]
    if not wanted:
        print("no stage matches"); return 2
    run = Run(config, args.repo, args.port, args.work)
    BLOCKED[0] = None
    print(f"LedgerGate pipeline ({config['track']}), profile {args.profile}, "
          f"{len(wanted)} stage(s), repo {run.repo.name}", flush=True)
    for stage in wanted:
        reason, seconds = run.stage(stage)
        if reason is None:
            print(f"{stage['name']:12} PASS    {seconds:5.0f} s", flush=True)
        elif stage["gate"]:
            print(f"{stage['name']:12} FAIL    {seconds:5.0f} s   {reason}")
            print(f"blocked at {stage['name']} (log: {run.work / 'logs' / (stage['name'] + '.log')})")
            BLOCKED[0] = stage["name"]
            return 1
        else:
            print(f"{stage['name']:12} REPORT  {seconds:5.0f} s   {reason} (not a gate)", flush=True)
    print("every gate passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
