"""Trace typed QuickBooks references, without treating references as postings."""

import json
import re
from collections import Counter, deque

import requests

from migration import require
from preservation.fields import ENHANCED, INCLUDE
from preservation import pagination
from qbo_migration import LISTS, TXNS, TYPES, filename
from qbo_queries import ALIASES, aliases
from qbo_reads import status
from qbo_reports import column, token

NAME = "LinkedRecords"
FILE = filename(NAME)
# Only fixed resources with an individual read operation. Source-defined names,
# URLs, custom fields and opaque IDs must never become network paths.
READABLE = {
    *LISTS,
    *TXNS,
    "Item",
    "Estimate",
    "PurchaseOrder",
    "Class",
    "Department",
    "Employee",
    "PaymentMethod",
    "Term",
    "TaxCode",
    "TaxRate",
    "TaxAgency",
    "TimeActivity",
    "ReimburseCharge",
    "TaxPayment",
    "CustomerType",
    "InventoryAdjustment",
    "ChangeOrder",
}
KNOWN = READABLE | {
    "Attachable",
    "Budget",
    "Project",  # Read via GraphQL, never a REST resource.
    "RecurringTransaction",
}
CANONICAL = {
    **TYPES,
    **{token(k): k for k in KNOWN},
    **{token(v): k for k, v in ALIASES.items()},
}
REFS = {name + "Ref": name for name in KNOWN if name != "Attachable"}
REFS.update(
    SalesTermRef="Term",
    SalesTaxCodeRef="TaxCode",
    DefaultTaxCodeRef="TaxCode",
    TaxableTaxCodeRef="TaxCode",
    NonTaxableTaxCodeRef="TaxCode",
    TxnTaxCodeRef="TaxCode",
    ItemCategoryRef="Item",
    CustomerTypeRef="CustomerType",
)
FINANCIAL = {*LISTS, *TXNS, "Item"}


def text(value):
    return str(value) if type(value) in (int, str) else ""


def canonical(value):
    raw = text(value)
    return (
        CANONICAL.get(token(raw), raw)
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]*", raw)
        else raw
    )


def references(obj, kind, base="", txn_col=None):
    """Report each occurrence with a JSON pointer, including duplicate line links."""
    if isinstance(obj, list):
        for i, child in enumerate(obj):
            yield from references(child, kind, f"{base}/{i}", txn_col)
    elif isinstance(obj, dict):
        for key, child in obj.items():
            path = base + "/" + key.replace("~", "~0").replace("/", "~1")
            if kind == "Project" and key == "data":
                # Only normalized project links are authoritative. External blobs are opaque.
                continue
            if key == "LinkedTxn":
                for i, link in enumerate(child if isinstance(child, list) else [child]):
                    ref = link if isinstance(link, dict) else {}
                    yield (
                        path + (f"/{i}" if isinstance(child, list) else ""),
                        canonical(ref.get("TxnType")),
                        text(ref.get("TxnId")),
                    )
            elif (
                key == "ColData"
                and txn_col is not None
                and isinstance(child, list)
                and txn_col < len(child)
            ):
                cell = child[txn_col]
                if (
                    isinstance(cell, dict)
                    and text(cell.get("id"))
                    and cell.get("value")
                ):
                    target = canonical(cell["value"])
                    if target in {
                        *TXNS,
                        "Estimate",
                        "PurchaseOrder",
                        "InventoryAdjustment",
                        "ChangeOrder",
                        "TaxPayment",
                    }:
                        yield f"{path}/{txn_col}", target, text(cell["id"])
            elif (
                key == "EntityRef"
                or key in REFS
                or key.endswith("AccountRef")
                or (key == "ParentRef" and kind in KNOWN)
            ):
                ref = child if isinstance(child, dict) else {}
                if key == "EntityRef":
                    target = canonical(ref.get("type") or obj.get("Type"))
                elif key == "ParentRef":
                    target = kind
                else:
                    target = REFS.get(key, "Account")
                if child is not None:
                    yield path, target, text(ref.get("value"))
            elif key not in {
                "CustomField",
                "CustomFields",
                "POCustomField",
            } and isinstance(child, (list, dict)):
                yield from references(child, kind, path, txn_col)


def scan(kind, obj, base="", report=False):
    if report:
        try:
            columns = obj["Columns"]["Column"]
            idx = next(i for i, c in enumerate(columns) if column(c) == "type")
        except (KeyError, TypeError, AttributeError, StopIteration):
            return
        yield from references(obj.get("Rows"), kind, "/Rows", idx)
    else:
        yield from references(obj, kind, base)


def lookup_key(kind, uid):
    return kind in READABLE and bool(re.fullmatch("[0-9]+", uid))


def missing(cap):
    """Find missing IDs only in this fresh capture. Never poll from a restored ZIP."""
    available = set()
    wanted = set()
    for kind, details in cap.meta["datasets"].items():
        report = details["kind"] == "report"
        auxiliary = "sourceName" in details or kind == pagination.NAME
        if not report and kind not in KNOWN and not auxiliary:
            continue
        with (cap.folder / filename(kind)).open() as src:
            for line in src:
                obj = json.loads(line)
                if not report and not auxiliary:
                    available.add((kind, text(obj.get("Id"))))
                # Secondary copies can point at missing documents. Never
                # treat the copies themselves as confirmed ledger records.
                source = kind
                if kind == pagination.NAME:
                    source, obj = obj["Type"], obj["data"]
                for _, target, uid in scan(source, obj, report=report):
                    if lookup_key(target, uid):
                        wanted.add((target, uid))
    # Do not issue the same failed lookup twice. A reference found later in
    # a recovered document is still eligible for a supplemental read.
    attempted = {(kind,uid) for kind, ids in cap.individual_attempts.items() for uid in ids}
    return available | attempted, sorted(wanted - available - attempted)


def record(body, kind, uid, path):
    found = [body[n] for n in aliases(kind) if n in body]
    row = found[0] if len(found) == 1 else None
    require(
        isinstance(row, dict)
        and row.get("Id") == uid
        and not row.get("sparse")
        and str(row.get("status") or row.get("Status") or "").lower() != "deleted",
        "Incomplete or mismatched linked record",
    )
    return {"Type": kind, "Id": uid, "data": row, "response": path}


def recover(cap, info):
    from qbo_backup import reason

    available, initial = cap.missing_links
    pending = deque(initial)
    seen = set(available)
    while pending:
        kind, uid = pending.popleft()
        if (kind, uid) in seen or not lookup_key(kind, uid):
            continue
        seen.add((kind, uid))
        if cap.get.throttled or cap.get.auth_failed:
            info.setdefault("errors", []).append(
                {
                    "reason": "QuickBooks reads paused. Some linked records could not be checked."
                }
            )
            break
        endpoint = f"{kind.lower()}/{uid}"
        try:
            if kind in ENHANCED:
                try:
                    body = cap.fetch(NAME, endpoint, include=INCLUDE)
                except (requests.HTTPError, ValueError) as error:
                    if (
                        status(error) not in (400, 403, 422)
                        and str(error) != "QuickBooks returned a fault"
                    ):
                        raise
                    info.setdefault("warnings", []).append(
                        {
                            "id": uid,
                            "reason": f"{kind} · Expanded fields unavailable. Retried with standard fields.",
                        }
                    )
                    body = cap.fetch(NAME, endpoint)
            else:
                body = cap.fetch(NAME, endpoint)
            found = record(body, kind, uid, info["responses"][-1]["path"])
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            info.setdefault("errors", []).append(
                {"id": uid, "entity": kind, "reason": f"{kind} · {reason(exc)}"}
            )
            continue
        yield found
        for _, target, target_id in scan(kind, found["data"]):
            if lookup_key(target, target_id) and (target, target_id) not in seen:
                pending.append((target, target_id))
    if info["count"]:
        info.setdefault("warnings", []).append(
            {
                "reason": "Some records were only returned by ID. Check the original lists before switching."
            }
        )


def replay(info, read):
    """Rebuild successful linked reads from raw responses in their original order."""
    seen = set()
    resources = {k.lower(): k for k in READABLE}
    for entry in info["responses"]:
        prefix, _, uid = entry.get("endpoint", "").partition("/")
        kind = resources.get(prefix)
        if not lookup_key(kind, uid) or (kind, uid) in seen:
            continue
        data = read(entry["path"])
        try:
            body = json.loads(data, parse_float=str)
            if not isinstance(body, dict) or "Fault" in body:
                continue
            saved = record(body, kind, uid, entry["path"])
        except ValueError:
            continue
        seen.add((kind, uid))
        yield saved


def verify(files, meta, raw):
    info = meta.get("datasets", {}).get(NAME, {})
    if FILE not in files and not info and not raw:
        return
    paths = [r["path"] for r in info.get("responses", [])]
    require(
        set(paths) == set(raw) and len(paths) == len(raw) and FILE in files,
        "Missing linked record evidence",
    )
    entries = list(replay(info, raw.__getitem__))
    require(
        entries == [json.loads(line) for line in files[FILE].splitlines()],
        "Recovered records differ from the original QuickBooks responses",
    )
    require(
        not any(row["Type"] in FINANCIAL for row in entries),
        "The main lists omitted financial records recovered by ID. Keep the backup and recapture before importing.",
    )


def interrupted(cap):
    info = cap.meta["datasets"].get(NAME)
    if not info or NAME in cap.meta["counts"]:
        return
    info["kind"] = "linked"
    count = 0
    with (cap.folder / FILE).open("x") as out:
        for saved in replay(info, lambda path: (cap.folder / path).read_bytes()):
            out.write(json.dumps(saved) + "\n")
            count += 1
    info["count"] = cap.meta["counts"][NAME] = count


def supplemental(files):
    for pos, line in enumerate(files.get(FILE, b"").splitlines(), 1):
        entry = json.loads(line)
        yield pos, entry["Type"], entry["data"]


def documents(folder, types):
    for kind in types:
        path = folder / filename(kind)
        if path.exists():
            with path.open() as lines:
                for line in lines:
                    yield kind, json.loads(line)
    if (folder / FILE).exists():
        with (folder / FILE).open() as lines:
            for line in lines:
                item = json.loads(line)
                if item["Type"] in types:
                    yield item["Type"], item["data"]


def title(obj):
    return next(
        (
            text(obj.get(k))
            for k in (
                "DocNumber",
                "PaymentRefNum",
                "DisplayName",
                "FullyQualifiedName",
                "Name",
                "FileName",
            )
            if text(obj.get(k))
        ),
        "",
    )


def index(files, coverage, keep=False):
    """Resolve against the exact type and ID. Never join ambiguous matches."""
    # US QuickBooks uses TAX and NON as line flags. A document-level
    # TxnTaxCodeRef or a company in another region still needs a real record.
    company = files.get(filename("CompanyInfo"), b"").splitlines()
    us = len(company) == 1 and json.loads(company[0]).get("Country") == "US"
    targets = {}
    links = []
    recovered = 0
    blocked = False
    for dataset in coverage:
        name = dataset["name"]
        report = dataset["kind"] == "report"
        auxiliary = "sourceName" in dataset or name == pagination.NAME
        if name not in KNOWN and not report and name != NAME and not auxiliary:
            continue
        for path in dataset["files"]:
            for pos, line in enumerate(files[path].splitlines(), 1):
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    continue
                kind = name
                prefix = ""
                description = None
                if "sourceName" in dataset:
                    description = "Additional · " + dataset["sourceName"]
                elif name == pagination.NAME:
                    kind, obj = obj["Type"], obj["data"]
                    description = "Conflicting version · " + kind
                    prefix = "/data"
                elif name == NAME:
                    kind, obj = obj["Type"], obj["data"]
                    prefix = "/data"
                    recovered += 1
                    blocked |= kind in FINANCIAL
                uid = text(obj.get("Id"))
                source = {
                    "type": description or kind,
                    "id": uid,
                    "title": title(obj),
                    "file": path,
                    "record": pos,
                }
                if uid and not report and not auxiliary:
                    key = kind, uid
                    targets[key] = source if key not in targets else None
                for pointer, target, tid in scan(
                    kind, obj, prefix, report
                ):
                    links.append(
                        (
                            source if keep else None,
                            pointer if keep or (us and target == "TaxCode") else None,
                            target,
                            tid,
                        )
                    )
    entries = []
    counts = Counter()
    for source, pointer, kind, uid in links:
        key = kind, uid
        dest = targets.get(key)
        if (us and kind == "TaxCode" and uid in ("TAX", "NON") and key not in targets
                and "/Line/" in pointer and pointer.endswith("/TaxCodeRef")):
            state = "builtin"
            dest = {"type": kind, "id": uid, "title": "Taxable" if uid == "TAX" else "Non-taxable"}
        elif kind == "StatementCharge" and uid:
            state = "unsupported"
        elif not uid or kind not in KNOWN:
            state = "unidentified"
        elif key not in targets:
            state = "missing"
        elif dest is None:
            state = "ambiguous"
        else:
            state = "recovered" if dest["file"] == FILE else "matched"
        counts[state] += 1
        if keep:
            entries.append(
                {
                    "source": source,
                    "pointer": pointer,
                    "target": dest or {"type": kind, "id": uid},
                    "state": state,
                }
            )
    return {
        "total": len(links),
        "matched": counts["matched"],
        "recovered": recovered,
        "recoveredLinks": counts["recovered"],
        "builtin": counts["builtin"],
        "unresolved": len(links) - counts["matched"] - counts["recovered"] - counts["builtin"],
        "blocksImport": blocked,
    }, entries
