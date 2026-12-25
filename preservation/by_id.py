"""Discover inventory adjustments and change orders, keeping source evidence."""

import json
import re
from datetime import date

import requests

from migration import require
from preservation import links
from qbo_migration import filename
from qbo_reports import column, explicit_empty, sections

REPORT = "InventoryAdjustmentList"
FILTER = "InventoryQuantityAdjustment"
KINDS = ("InventoryAdjustment", "ChangeOrder")


def discover(wanted, obj, kind="", report=False):
    # Only typed references and transaction cells may yield IDs. A custom field
    # named "id" or an account named "Change Order" is not a transaction.
    for _, target, uid in links.scan(kind, obj, report=report):
        if target in wanted and re.fullmatch("[0-9]+", uid):
            wanted[target].add(uid)


def window(body, start, end, found):
    header = body["Header"]
    require(
        header["ReportName"] == "TransactionList"
        and header["StartPeriod"] == start
        and header["EndPeriod"] == end,
        "QuickBooks returned a different report or date range.",
    )
    if explicit_empty(body):
        return
    labels = [column(c) for c in body["Columns"]["Column"]]
    require(
        labels.count("type") == labels.count("date") == 1,
        "The report did not identify transaction types and dates.",
    )
    kind, day = labels.index("type"), labels.index("date")
    count = 0
    for _, cells in sections(body["Rows"]["Row"]):
        cell = cells[kind]
        uid = links.text(cell.get("id"))
        posted = date.fromisoformat(cells[day]["value"]).isoformat()
        require(
            links.canonical(cell["value"]) == "InventoryAdjustment"
            and re.fullmatch("[0-9]+", uid)
            and start <= posted <= end
            and found.get(uid, posted) == posted,
            "A filtered report row has a missing ID, conflicting date or unexpected type.",
        )
        found[uid] = posted
        count += 1
    require(count, "No rows and no explicit empty-report confirmation.")


def inventory_scan(cap, info):
    report = cap.meta["datasets"].get(REPORT, {})
    dates = {}
    scan = info["discovery"] = dict(
        method="TransactionList",
        transactionType=FILTER,
        start=cap.meta.get("historyFrom", cap.meta["from"]),
        end=cap.meta["through"],
        windows=0,
        verifiedWindows=0,
    )
    if report.get("state") != "saved":
        info.setdefault("errors", []).append(
            dict(
                reason="The inventory report did not cover the entire period. Available IDs were still requested."
            )
        )
    if report:
        with (cap.folder / filename(REPORT)).open() as rows:
            for part, line in zip(report["windows"], rows, strict=True):
                scan["windows"] += 1
                start, end = part["start"], part["end"]
                try:
                    window(json.loads(line), start, end, dates)
                    scan["verifiedWindows"] += 1
                except (
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                    AttributeError,
                ):
                    info.setdefault("errors", []).append(
                        dict(
                            start=start,
                            end=end,
                            reason="Check the inventory report. Dates, transaction IDs or explicit confirmation of an empty result are missing or inconsistent.",
                        )
                    )
    scan["reportIds"] = len(dates)
    cap.references[KINDS[0]].update(dates)
    return dates


def summary(scan):
    """State the denominator explicitly. A successful lookup only covers known IDs."""
    if not scan.get("discovered"):
        text = "No IDs found."
    else:
        text = f"Saved {scan['saved']} of {scan['discovered']} identified records."
    if scan.get("method") == "TransactionList":
        text += f" Inventory report range {scan['start']} to {scan['end']}."
        if scan["windows"]:
            text += f" Confirmed {scan['verifiedWindows']} of {scan['windows']} returned periods."
    return text


def detail(body, kind, uid):
    require(
        isinstance(body, dict) and "Fault" not in body, "QuickBooks returned a fault"
    )
    return links.record(body, kind, uid, "")["data"]


def capture(cap, kind, info):
    from qbo_backup import reason

    dates = {}
    if kind == "InventoryAdjustment":
        dates = inventory_scan(cap, info)
    else:
        info["discovery"] = dict(method="References")
        info.setdefault("errors", []).append(
            dict(
                reason="Only referenced change orders can be checked. The full list remains unverified."
            )
        )
    scan = info["discovery"]
    attempted = cap.individual_attempts[kind]
    while pending := sorted(cap.references[kind] - attempted):
        for uid in pending:
            if cap.get.auth_failed or cap.get.throttled:
                info.setdefault("errors", []).append(
                    dict(
                        reason="QuickBooks reads paused. Some IDs could not be requested."
                    )
                )
                break
            attempted.add(uid)
            try:
                obj = detail(cap.fetch(kind, kind.lower() + "/" + uid), kind, uid)
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                info.setdefault("errors", []).append(dict(id=uid, reason=reason(exc)))
                continue
            if kind == "InventoryAdjustment":
                posted = obj.get("TxnDate")
                if uid in dates and dates[uid] != posted:
                    info.setdefault("errors", []).append(
                        dict(id=uid, reason="The report and adjustment dates differ.")
                    )
                elif uid not in dates and (
                    not isinstance(posted, str)
                    or scan["start"] <= posted <= scan["end"]
                ):
                    info.setdefault("errors", []).append(
                        dict(
                            id=uid,
                            reason="An adjustment was found outside the filtered list.",
                        )
                    )
            yield obj
        if cap.get.auth_failed or cap.get.throttled:
            break
    scan.update(
        discovered=len(cap.references[kind]),
        requested=len(attempted),
        saved=info["count"],
    )


def replay(info, kind, read):
    seen = set()
    for entry in info.get("responses", []):
        prefix, _, uid = entry.get("endpoint", "").partition("/")
        if prefix != kind.lower() or not re.fullmatch("[0-9]+", uid):
            continue
        data = read(entry["path"])
        try:
            obj = detail(json.loads(data, parse_float=str), kind, uid)
        except (ValueError, UnicodeError, TypeError):
            continue
        require(uid not in seen, "Duplicate individual QuickBooks response")
        seen.add(uid)
        yield obj


def verify(files, meta, raw):
    # Older archives did not record individual endpoints.
    if not meta.get("individualReads") and not any(
        r.get("endpoint")
        for k in KINDS
        for r in meta.get("datasets", {}).get(k, {}).get("responses", [])
    ):
        return
    paths = []
    for kind in KINDS:
        info = meta["datasets"].get(kind, {})
        paths.extend(r["path"] for r in info.get("responses", []))
        require(
            all(
                e["path"] in raw and e["path"].endswith("-" + kind + ".json")
                for e in info.get("responses", [])
            ),
            "Missing individual QuickBooks response",
        )
        actual = [
            json.loads(line, parse_float=str)
            for line in files.get(filename(kind), b"").splitlines()
        ]
        require(
            actual == list(replay(info, kind, raw.__getitem__))
            and len(actual) == info.get("count", 0),
            kind + " records differ from the original QuickBooks responses",
        )
    require(
        len(paths) == len(raw) and set(paths) == set(raw),
        "Missing individual QuickBooks evidence",
    )


def interrupted(cap):
    for kind in KINDS:
        info = cap.meta["datasets"].get(kind)
        if not info or kind in cap.meta["counts"]:
            continue
        info["kind"] = "entity"
        count = 0
        with (cap.folder / filename(kind)).open("x") as out:
            for obj in replay(
                info, kind, lambda name: (cap.folder / name).read_bytes()
            ):
                out.write(json.dumps(obj) + "\n")
                count += 1
        info["count"] = cap.meta["counts"][kind] = count
