"""Run paired synthetic companies, retaining a short replay command for every failure."""
import argparse
import collections
import json
import os
from pathlib import Path
import time
import traceback

# The standalone generator always uses an isolated SQLite working engine.
if __name__ == "__main__":
    os.environ["OWNBOOK_ENGINE"] = "sqlite"
    os.environ.setdefault("POLARS_MAX_THREADS", "2")
from preservation.generated_companies import FAULTS, exercise, qbo_files, xero_files

PROVIDERS = {"quickbooks": qbo_files, "xero": xero_files}


def check_rotation(summary, seed, pairs):
    """Scheduled runs cover complete rotations for both providers."""
    cycles, extra = divmod(pairs, len(FAULTS))
    expected = collections.Counter()
    for provider in PROVIDERS:
        for reason in FAULTS.values():
            outcome = "restored" if reason is None else "rejected"
            expected[provider + "." + outcome] += cycles
    if (extra or not cycles or summary.get("pairs") != pairs or summary.get("seed") != seed
            or summary.get("failures") != 0 or summary.get("counts") != dict(expected)):
        raise ValueError("Incomplete or inconsistent generated company results")


def run(seed, pairs, only=None, fault=None, *, on_failure=None):
    started = time.monotonic()
    counts = collections.Counter()
    failures = []
    for index in range(pairs):
        case = seed + index
        # Avoid biasing a particular seed towards the same fault every day.
        mode = fault or tuple(FAULTS)[(index + seed // 2048) % len(FAULTS)]
        for name, provider in PROVIDERS.items():
            if only and only != name:
                continue
            try:
                counts[name + "." + exercise(provider, case, mode)] += 1
            except Exception:
                repeat = f".venv/bin/python -B -m migration_quality.campaign --seed {case} --pairs 1 --provider {name} --fault {mode}"
                failure = dict(provider=name, seed=case, fault=mode, replay=repeat, error=traceback.format_exc())
                failures.append(failure)
                if on_failure:
                    on_failure(failure)
                print(json.dumps(failure), flush=True)
        if (index+1) % 64 == 0:
            print(f"{index+1}/{pairs} pairs checked, {len(failures)} failures", flush=True)
    result = dict(seed=seed, pairs=pairs, counts=dict(counts), failures=failures,
                  seconds=round(time.monotonic()-started, 2))
    print(json.dumps({**result, "failures":len(failures)}), flush=True)
    return result


def save_pending(path, failures):
    keys = sorted({(r["provider"], r["seed"], r["fault"]) for r in failures})
    data = [dict(provider=name, seed=seed, fault=fault) for name, seed, fault in keys]
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n")
    temp.replace(path)


def checked_run(args):
    pending = args.pending
    cases = json.loads(pending.read_text()) if pending and pending.exists() else []
    unresolved = []
    for item in cases:
        if item["provider"] not in PROVIDERS or item["fault"] not in FAULTS:
            raise ValueError("Unknown pending migration case. Keep it for review.")
        check = run(item["seed"], 1, item["provider"], item["fault"])
        unresolved.extend(check["failures"])
    def checkpoint(failure):
        # Keep earlier replay keys until a complete run has finished, even
        # if the process stops between the QuickBooks and Xero checks.
        cases.append(failure)
        save_pending(pending, cases)

    result = run(args.seed, args.pairs, args.provider, args.fault,
                 on_failure=checkpoint if pending else None)
    unresolved.extend(result["failures"])
    if pending:
        # A fresh seed must never make an unresolved failure appear fixed.
        save_pending(pending, unresolved)
    return bool(unresolved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--pairs", type=int, default=len(FAULTS))
    parser.add_argument("--provider", choices=PROVIDERS)
    parser.add_argument("--fault", choices=FAULTS)
    parser.add_argument("--pending", type=Path, help="Retry unresolved generated failures and save new ones")
    args = parser.parse_args()
    if args.pairs < 1 or args.seed < 0:
        parser.error("Use a nonnegative seed and a positive number of pairs.")
    raise SystemExit(checked_run(args))
