"""Trace report periods back to the exact QuickBooks responses in a capture."""

import json
import re

from migration import require
from qbo_reads import digest, limited


def raw_kind(path):
    match = re.fullmatch(r"raw/[0-9]{6,}-([A-Za-z]+)\.json", path)
    return match[1] if match else None


def classify(payload):
    """Retain compact fingerprints instead of keeping all raw reports in memory."""
    try:
        body = json.loads(payload, parse_float=str)
        if isinstance(body, dict):
            if limited(body):
                return "Incomplete response", None
            if "Fault" in body:
                return "QuickBooks error", None
            if isinstance(body.get("Header"), dict) and isinstance(
                body.get("Rows"), dict
            ):
                return "Other response", digest(body)
    except (ValueError, UnicodeError, TypeError):
        pass
    return "Unreadable response", None


def for_archive(db, key, repo):
    from capture import verified_files
    from qbo_backup import REPORTS_ALL, CHECKPOINTS

    from preservation import projects

    project_raw = {}
    reports = set(REPORTS_ALL) | CHECKPOINTS.keys()
    files, raw = {}, {}
    for path, payload in verified_files(db, key, repo):
        if "/" not in path:
            files[path] = payload
        elif raw_kind(path) == projects.NAME:
            project_raw[path] = payload
        elif raw_kind(path) in reports:
            raw[path] = classify(payload)
    if "source.json" in files and (project_raw or "project.jsonl" in files):
        projects.verify(files, json.loads(files["source.json"]), project_raw)
    return files, raw


def matches(name, entry, window, part, raw):
    from qbo_backup import CHECKPOINTS
    import qbo_aging

    path = entry["path"]
    status = entry.get("status", 200)
    if (
        raw_kind(path) != name
        or path != window["path"]
        or status != 200
        or raw.get(path, (None, None))[1] != digest(part)
    ):
        return False
    endpoint = entry.get("endpoint")
    expected = "TrialBalance" if name in CHECKPOINTS else name
    if name == "InventoryAdjustmentList":
        expected = "TransactionList"
    if (
        endpoint
        and endpoint != "reports/" + expected
        and not (name == "GeneralLedger" and endpoint == "reports/GeneralLedgerDetail")
    ):
        return False
    params = entry["params"]
    if name in qbo_aging.REPORTS:
        return params == qbo_aging.params(name, window["end"])
    if name in CHECKPOINTS or name == "TrialBalance":
        return params == dict(
            start_date=window["start"],
            end_date=window["end"],
            accounting_method="Accrual",
        )
    return (
        params.get("start_date") == window["start"]
        and params.get("end_date") == window["end"]
    )


def inspect(name, info, files, raw):
    """Compare each browseable row with its selected original, including retries."""
    from qbo_migration import filename

    entries = info.get("responses", [])
    windows = info.get("windows", [])
    declared = {entry["path"]: entry for entry in entries}
    originals = {p for p in raw if raw_kind(p) == name}
    matched = {}
    lines = files.get(filename(name), b"").splitlines()
    for pos, (part, window) in enumerate(zip(lines, windows), 1):
        path = window["path"]
        if path not in declared or path in matched:
            continue
        try:
            if matches(
                name, declared[path], window, json.loads(part, parse_float=str), raw
            ):
                matched[path] = pos
        except (KeyError, ValueError, TypeError):
            continue
    consistent = (
        len(matched) == len(lines) == len(windows) == info.get("count", 0)
        and (info.get("state") != "saved" or bool(lines))
        and set(declared) == originals
        and len(declared) == len(entries)
    )
    attempts = []
    for path in sorted(originals):
        entry = declared.get(path, {})
        params = entry.get("params", {})
        first = params.get("start_date", params.get("report_date"))
        last = params.get("end_date", params.get("report_date"))
        attempts.append(
            dict(
                path=path,
                start=first,
                end=last,
                status=entry.get("status"),
                record=matched.get(path),
                outcome="Saved period"
                if path in matched
                else (
                    "HTTP error"
                    if entry.get("status", 200) != 200 and raw[path][1]
                    else raw[path][0]
                ),
            )
        )
    return dict(
        attempts=attempts,
        matched=len(matched),
        selected=len(lines),
        consistent=consistent,
    )


def verify_controls(meta, files, raw):
    """Only trust closing, opening, history and aging evidence tied to its original."""
    from qbo_backup import CHECKPOINTS, prior_day
    import qbo_aging

    if not meta.get("reportWindows"):
        return
    controls = set(CHECKPOINTS) | {"TrialBalance"} | qbo_aging.REPORTS
    for name in sorted(controls):
        info = meta["datasets"].get(name, {})
        if info.get("state") != "saved":
            continue
        audit = inspect(name, info, files, raw)
        require(
            audit["consistent"] and audit["matched"] == 1,
            f"{name} differs from its original response or has incomplete windows",
        )
        period = info["windows"][0]
        start, end = meta["from"], meta["through"]
        if name in CHECKPOINTS:
            start = end = prior_day(meta[CHECKPOINTS[name]])
        require(
            period["start"] == start and period["end"] == end,
            f"Unexpected {name} checkpoint dates",
        )


def interrupted(cap):
    """Only rebuild periods durably accepted before the interruption."""
    from qbo_backup import REPORTS_ALL, CHECKPOINTS
    from qbo_migration import filename

    known = set(REPORTS_ALL) | CHECKPOINTS.keys()
    for kind, info in cap.meta["datasets"].items():
        if kind not in known or kind in cap.meta["counts"]:
            continue
        info.update(kind="report", state="partial", count=0)
        with (cap.folder / filename(kind)).open("x", encoding="utf-8") as out:
            for period in info.get("windows", []):
                path = period["path"]
                require(raw_kind(path) == kind, "Invalid report checkpoint")
                payload = (cap.folder / path).read_bytes()
                require(
                    classify(payload)[1] is not None, "Invalid saved report response"
                )
                out.write(
                    json.dumps(json.loads(payload, parse_float=str), allow_nan=False)
                    + "\n"
                )
                info["count"] += 1
        cap.meta["counts"][kind] = info["count"]
