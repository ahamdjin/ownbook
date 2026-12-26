"""Local, offline migration checks. Poll on a timer, run only on changes or a new day."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "output/migration-quality"
# Follow the first-party source folders rather than enumerating individual host
# features. Ignore generated SDK state and local builds, which can change during tests.
WATCH = (
    "qbo_files", "qbo_conversion", "xero_files", "preservation", "migration_tools",
    "tryton_engine", "tests", "examples", "migration_quality", "web", "benchmarks",
    "desktop", "macos", "windows", "twenty",
    "brand/colors.css", "brand/twenty-theme.css", "brand/shell.css",
)
SKIP = {
    "__pycache__", "node_modules", "dist", ".git", ".venv", "output",
    ".build", ".generated", ".twenty", ".yarn", "data",
}
EXTENSIONS = {
    ".py", ".sql", ".lock", ".json", ".txt", ".csv", ".xlsx", ".ts", ".tsx",
    ".mjs", ".js", ".cjs", ".css", ".html", ".yaml", ".yml", ".sh", ".go", ".swift",
}
EXECUTABLES = {"twenty/compose", "twenty/cli"}


def fingerprint(root):
    files = [p for p in root.iterdir() if p.is_file() and p.suffix in EXTENSIONS]
    for folder in WATCH:
        if (root / folder).is_file():
            files.append(root / folder)
            continue
        for parent, dirs, names in os.walk(root / folder):
            dirs[:] = [d for d in dirs if d not in SKIP]
            for name in names:
                path = Path(parent) / name
                if path.suffix in EXTENSIONS or path.relative_to(root).as_posix() in EXECUTABLES:
                    files.append(path)
    digest = sha256()
    for p in sorted(files):
        if not p.is_symlink():
            digest.update(p.relative_to(root).as_posix().encode() + b"\0")
            digest.update(sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def plan(previous, revision, now, force=None):
    # If asleep at 03:00 the first interval after wake catches up.
    day = (now - timedelta(hours=3)).date().isoformat()
    deep = force == "daily" or (not force and bool(previous) and previous.get("daily") != day)
    if not force and not deep and previous.get("revision") == revision:
        return None
    from tests.generated_companies import FAULTS
    stride = max(4096, 64 * len(FAULTS))
    return dict(revision=revision, daily=day if deep else previous.get("daily", day),
                mode="daily" if deep else "change", seed=now.date().toordinal()*2*stride + (0 if deep else stride),
                pairs=len(FAULTS) * (64 if deep else 1), started=now.isoformat(timespec="seconds"))


def write(report):
    temp = REPORTS / "latest.tmp"
    temp.write_text(json.dumps(report, indent=2) + "\n")
    temp.replace(REPORTS / "latest.json")


def notify():
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/osascript", "-e",
            'display notification "Check output/migration-quality/latest.json in the development project." '
            'with title "OwnBook migration check failed"'], timeout=15, check=False)


def check_log(name, output, work):
    if name == "companies":
        from .campaign import check_rotation
        summary = json.loads(output.splitlines()[-1])
        check_rotation(summary, work["seed"], work["pairs"])
        return {"counts": summary["counts"]}
    matches = re.findall(r"^Ran (\d+) tests? in [^\n]+\n\s*OK(?: \(([^)]*)\))?$", output, flags=re.M)
    if not matches:
        raise ValueError(name + " did not report a completed test run")
    count, details = matches[-1]
    skipped = re.search(r"skipped=(\d+)", details)
    skipped = int(skipped[1]) if skipped else 0
    if int(count) <= skipped:
        raise ValueError(name + " did not execute any tests")
    return {"tests": int(count), "skipped": skipped, "executed": int(count) - skipped}


def step_timeout(name, pairs):
    # A loaded Mac took about 1.1s per pair (both providers). Keep the
    # existing floor but scale the overnight budget with the case registry.
    return max(3600, 2 * pairs) if name == "companies" else 3600


def run(force=None):
    import fcntl
    REPORTS.mkdir(parents=True, exist_ok=True)
    with (REPORTS / "runner.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0 if not force else 2
        latest = REPORTS / "latest.json"
        previous = json.loads(latest.read_text()) if latest.exists() else {}
        if previous.get("status") == "running":
            previous = {"status":"interrupted"}  # Interrupted while locked. Retry instead of accepting a stale receipt.
        work = plan(previous, fingerprint(ROOT), datetime.now(), force)
        if not work:
            return int(previous.get("status") != "passed")
        work.update(status="running", steps={})
        write(work)
        try:
            tasks = {
                "regression": ["-m", "unittest", "discover"],
                "companies": ["-m", "migration_quality.campaign", "--pairs", str(work["pairs"]),
                              "--seed", str(work["seed"]), "--pending", str(REPORTS/"pending.json")],
            }
            if work["mode"] == "daily" and (ROOT/"data/migration-audit/pg-tools/local/bin/pg_ctl").is_file():
                tasks["postgres"] = ["benchmarks/isolated_tryton.py", "-m", "unittest",
                                     "preservation.test_import_audit", "preservation.test_manual_integrity",
                                     "preservation.test_migration_checks", "preservation.test_connected_evidence",
                                     "preservation.test_evidence", "preservation.test_financial_columns",
                                     "preservation.test_connections", "tryton_engine.test_commit",
                                     "migration_quality.test_posting_parity",
                                     "tests.test_workflows.ExtendedWorkflows.test_corrections_keep_bank_identity_and_description",
                                     "preservation.test_report_fields.ReportFields.test_nested_review_reconciliation_and_portable_restore"]
            env = dict(os.environ, OWNBOOK_ENGINE="sqlite", POLARS_MAX_THREADS="2", PYTHONUNBUFFERED="1")
            for name, args in tasks.items():
                started = time.monotonic()
                log = REPORTS / (name + ".log")
                limit = step_timeout(name, work["pairs"])
                step = dict(log=log.name)
                with log.open("w") as target:
                    try:
                        result = subprocess.run([sys.executable, "-B", *args], cwd=ROOT, env=env,
                                                stdout=target, stderr=subprocess.STDOUT, timeout=limit)
                        step["exit"] = result.returncode
                    except subprocess.TimeoutExpired:
                        # Keep the incomplete log and still run independent checks.
                        step.update(exit=124, error=f"{name} timed out after {limit} seconds")
                step["seconds"] = round(time.monotonic()-started, 1)
                if not step["exit"]:
                    try:
                        step.update(check_log(name, log.read_text(), work))
                    except (ValueError, IndexError, AttributeError) as exc:
                        step.update(exit=1, error=str(exc))
                work["steps"][name] = step
                if step["exit"]:
                    # Keep failure evidence even after the next successful run.
                    with (REPORTS/"failures.log").open("a") as failures:
                        failures.write(json.dumps(work) + "\n" + log.read_text() + "\n")
                write(work)
            work["status"] = "failed" if any(s["exit"] for s in work["steps"].values()) else "passed"
        except Exception:
            work.update(status="failed", error=traceback.format_exc())
        work["finished"] = datetime.now().isoformat(timespec="seconds")
        write(work)
        if work["mode"] == "daily":
            (REPORTS/"daily.json").write_text(json.dumps(work, indent=2) + "\n")
        if work["status"] == "failed":
            notify()
            return 1
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", choices=("daily", "change"))
    sys.exit(run(parser.parse_args().force))
