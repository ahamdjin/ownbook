"""Save recent Intuit changes separately from the company snapshot.

CDC has no end cursor. Never delete from the snapshot or replay a change as a
second posting. Keep the exact responses even when a group needs splitting.
"""

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

import requests

from migration import require
from qbo_migration import LISTS, TXNS, filename
from qbo_queries import ALIASES, PAGING
from qbo_reads import digest, status

NAME = "RecentChanges"
FILE = filename(NAME)
# Only business record types. Singleton settings, plans, rates and classification
# endpoints have no comparable record IDs. Intuit excludes the five types below.
EXCLUDED = {
    "JournalCode",
    "TaxAgency",
    "TaxCode",
    "TaxRate",
    "TimeActivity",
    "Entitlements",
    "CompanyInfo",
    "Preferences",
    "ExchangeRate",
    "TaxClassification",
}
LIMIT = 1000
KEYS = {alias: kind for kind, alias in ALIASES.items()}


def start_time():
    # Leave room for transit time within the rolling 30-day window.
    return datetime.now(UTC).replace(second=0, microsecond=0)


def identity(kind, obj):
    # RecurringTransaction wraps the template. Its RecurDataRef is distinct
    # from the underlying transaction ID. Do not rewrite the original wrapper.
    uid = obj.get("Id")
    if kind == "RecurringTransaction" and uid is None and len(obj) == 1:
        name, child = next(iter(obj.items()))
        if name in (*TXNS, "Estimate", "PurchaseOrder") and isinstance(child, dict):
            ref = child.get("RecurDataRef")
            if isinstance(ref, dict) and isinstance(child.get("RecurringInfo"), dict):
                uid = ref.get("value")
    return uid if isinstance(uid, str) and uid.strip() else None


def unpack(body):
    """Keep recognizable rows even when another part of the envelope is damaged."""
    rows, issues = [], set()
    parts = body.get("CDCResponse")
    if not isinstance(parts, list) or not parts:
        return [], {"No change response"}, False
    reported = 0
    for envelope in parts:
        pages = envelope.get("QueryResponse") if isinstance(envelope, dict) else None
        if not isinstance(pages, list) or not pages or "Fault" in envelope:
            issues.add("Incomplete change response")
            if not isinstance(pages, list):
                continue
        for page in pages:
            if not isinstance(page, dict):
                issues.add("Unreadable change page")
                continue
            before = len(rows)
            for key, items in page.items():
                if key in PAGING:
                    continue
                if not isinstance(items, list) or key == "Fault":
                    issues.add("Unreadable change list")
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        issues.add("Unreadable change entry")
                        continue
                    if not identity(key, item):
                        issues.add("Change without a source ID")
                    rows.append((KEYS.get(key, key), item))
            if (
                page.get("startPosition", 1) != 1
                or page.get("maxResults", len(rows) - before) != len(rows) - before
            ):
                issues.add("Change page size or position differs")
            total = page.get("totalCount", 0)
            if type(total) is int and total >= 0:
                reported = max(reported, total)
            else:
                issues.add("Invalid change count")
    return rows, issues, len(rows) >= LIMIT or reported > len(rows)


def unique(rows, path, seen):
    for kind, item in rows:
        key = (kind, digest(item))
        if key not in seen:
            seen.add(key)
            yield {
                "Type": kind,
                "Id": item.get("Id"),
                "Status": "Deleted" if deleted(item) else "Changed",
                "response": path,
                "data": item,
            }


def replay(raw):
    """Rebuild a flat index from stored successful responses in request order."""
    seen = set()
    for path, data in raw:
        try:
            body = json.loads(data, parse_float=str)
        except ValueError:
            continue
        if isinstance(body, dict) and "Fault" not in body:
            rows, _, _ = unpack(body)
            yield from unique(rows, path, seen)


def interrupted(cap, types):
    info = cap.meta["datasets"].get(NAME)
    if not info or NAME in cap.meta["counts"]:
        return
    responses = info.get("responses", [])
    info.update(
        kind="changes",
        state="partial",
        requested=[k for k in types if k not in EXCLUDED],
        since=responses[0]["params"].get("changedSince") if responses else None,
    )
    count = 0
    raw = ((r["path"], (cap.folder / r["path"]).read_bytes()) for r in responses)
    with (cap.folder / FILE).open("x") as out:
        for row in replay(raw):
            out.write(json.dumps(row) + "\n")
            count += 1
    info["count"] = cap.meta["counts"][NAME] = count


def capture(cap, info, types):
    from qbo_backup import FAULTS, fault_code, reason

    now = start_time()
    window = timedelta(days=30) - timedelta(minutes=10)
    kinds = [k for k in types if k not in EXCLUDED]
    info.update(since=(now - window).isoformat(), requested=kinds, checked=[])
    seen = set()

    def request(group, interval):
        names = ",".join(group)
        since = (now - interval).isoformat()

        def error(message):
            info.setdefault("errors", []).append(
                dict(reason=f"{', '.join(group)} · {message}")
            )

        def split():
            middle = len(group) // 2
            yield from request(group[:middle], interval)
            yield from request(group[middle:], interval)

        try:
            body = cap.fetch(NAME, "cdc", entities=names, changedSince=since)
        except (requests.RequestException, ValueError) as exc:
            if len(group) > 1 and (
                status(exc) in (400, 422) or str(exc) == "QuickBooks returned a fault"
            ):
                yield from split()
            else:
                code = fault_code(getattr(exc, "response", None))
                if len(group) == 1 and (group[0], code) in {
                    ("TaxPayment", "5030"), ("ChangeOrder", "9347")
                }:
                    # Keep original requests, faults and the precise coverage
                    # denominator. Unsupported is separate from checked.
                    message = f"{group[0]} · Intuit {code} · {FAULTS[code]}"
                    info.setdefault("unsupported", {})[group[0]] = code
                    info.setdefault("warnings", []).append(dict(reason=message))
                    if group[0] == "ChangeOrder":
                        dataset = cap.meta["datasets"].get(group[0])
                        if dataset:
                            dataset.setdefault("errors", []).append(dict(reason=message))
                else:
                    error(reason(exc))
            return
        path = info["responses"][-1]["path"]
        rows, issues, cut = unpack(body)
        if any(kind not in group for kind, _ in rows):
            issues.add("Additional record type returned")
        yield from unique(rows, path, seen)
        if (cut or issues) and len(group) > 1:
            yield from split()
            return
        for message in sorted(issues):
            error(message)
        if cut:
            if interval == window:
                error(
                    "QuickBooks reached a change limit or reported more results. Earlier changes may be missing."
                )
            # A shorter window may disclose omitted recent rows. We have no
            # upper bound argument to prove coverage of older changes.
            if interval > timedelta(hours=1):
                yield from request(group, interval / 4)
        elif not issues and interval == window:
            info["checked"].extend(group)

    for i in range(0, len(kinds), 8):
        yield from request(kinds[i : i + 8], window)


def deleted(obj):
    return str(obj.get("status") or obj.get("Status")).lower() == "deleted"


def version_changed(before, after):
    def stamp(obj):
        meta = obj.get("MetaData")
        return meta.get("LastUpdatedTime") if isinstance(meta, dict) else None

    for key in ("TotalAmt", "Balance", "UnappliedAmt"):
        if before.get(key) is not None and after.get(key) is not None:
            try:
                if Decimal(str(before[key])) != Decimal(str(after[key])):
                    return True
            except InvalidOperation:
                return True
    return any(
        a is not None and b is not None and a != b
        for a, b in (
            (before.get("SyncToken"), after.get("SyncToken")),
            (stamp(before), stamp(after)),
            (before.get("Active"), after.get("Active")),
            (before.get("TxnDate"), after.get("TxnDate")),
        )
    )


def compare(files, meta):
    """Compare by type and exact ID. Never infer matches from labels or amounts."""
    info = meta.get("datasets", {}).get(NAME, {})
    if FILE not in files and not info and not meta.get("changeCheck"):
        return None
    entries = [json.loads(line) for line in files.get(FILE, b"").splitlines()]
    latest = {}
    types = set(info.get("requested", []))
    needed = {(e["Type"], identity(e["Type"], e["data"])) for e in entries}
    for kind in types & {k for k, _ in needed}:
        for pos, line in enumerate(files.get(filename(kind), b"").splitlines(), 1):
            obj = json.loads(line)
            uid = identity(kind, obj) if isinstance(obj, dict) else None
            if isinstance(uid, str) and (kind, uid) in needed:
                latest[kind, uid] = (pos, obj)
    issues = []
    totals = Counter()
    for number, entry in enumerate(entries, 1):
        kind = entry["Type"]
        row = entry["data"]
        uid = identity(kind, row)
        if kind not in types or not isinstance(uid, str) or not uid:
            totals["unidentified"] += 1
            continue
        pos, original = latest.get((kind, uid), (None, None))
        if deleted(row):
            totals["deleted"] += 1
            if original is None or deleted(original):
                continue
            # An inactive Account and its CDC tombstone can denote the exact
            # same revision. Keep both originals. Never excuse a later deletion.
            updated = (original.get("MetaData") or {}).get("LastUpdatedTime")
            if (kind == "Account" and original.get("Active") is False and updated
                    and updated == (row.get("MetaData") or {}).get("LastUpdatedTime")
                    and not version_changed(original, row)):
                continue
            note = "Deleted but present in the main list"
        elif original is None:
            note = "Only found in recent changes"
        elif kind == "RecurringTransaction" and "Id" not in row and "Id" not in original:
            if original.keys() == row.keys() and not version_changed(
                next(iter(original.values())), next(iter(row.values()))
            ):
                continue
            note = "Different recurring template version in the main list"
        elif version_changed(original, row):
            note = "Different version in the main list"
        else:
            continue
        issues.append(
            dict(
                kind=kind,
                id=uid,
                reason=note,
                record=number,
                original=pos,
                file=filename(kind),
                blocksImport=kind in (*LISTS, *TXNS, "Item"),
            )
        )
    return dict(
        since=info.get("since"),
        count=len(entries),
        deleted=totals["deleted"],
        requested=len(types),
        checked=len(info.get("checked", [])),
        unsupported=info.get("unsupported", {}),
        state=info.get("state", "missing"),
        conflicts=issues,
        blocksImport=any(i["blocksImport"] for i in issues),
    )


def verify(files, meta, raw):
    if raw or FILE in files:
        expected = [
            digest(row)
            for row in replay(
                sorted(raw.items(), key=lambda r: int(r[0][4:].split("-")[0]))
            )
        ]
        actual = [
            digest(json.loads(line)) for line in files.get(FILE, b"").splitlines()
        ]
        require(
            expected == actual,
            "Recent changes differ from the original QuickBooks responses",
        )
        kinds = {json.loads(line)["Type"] for line in files.get(FILE, b"").splitlines()}
        require(
            (kinds & {*TXNS, *LISTS, "Item"})
            <= set(meta["datasets"][NAME].get("requested", [])),
            "Recent change categories do not match the source",
        )
    summary = compare(files, meta)
    if summary:
        require(
            not summary["blocksImport"],
            "Recent QuickBooks changes conflict with this backup. Review the affected records and start a fresh backup before importing.",
        )
