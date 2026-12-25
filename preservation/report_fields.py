"""Source-scoped fields backed by immutable uploads, including non-posting reports."""

from collections import Counter
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid5

from migration import require
from preservation.reader import original, tables


def indexed_tables(blobs, enabled, *, preserve_text=False, strict=False, csv_checks=False, meta=None):
    # Keep one decoder and one expansion budget across all uploads.
    origin = {"strict": 2 if strict == 2 else True} if strict else {}
    def uploads():
        for name, raw in blobs:
            if enabled:
                origin.update(upload=name, digest=sha256(raw).hexdigest(), sheet=-1)
            yield name, raw
    offset = 0
    previous = None
    for title, rows in tables(uploads(), preserve_text=preserve_text, strict=strict, csv_checks=csv_checks,
                              meta=meta, origin=origin):
        item = dict(origin)
        if enabled:
            origin["sheet"] += 1
            item["sheet"] = origin["sheet"]
            if item["sheet"] == 0:
                offset, previous = 0, None
            # Before nested decoding each inner ZIP occupied one slot. Keep
            # corrections on subsequent siblings bound to their original rows.
            chain = item.get("archivePath")
            if chain:
                if previous == chain[0]:
                    offset += 1
                previous = chain[0]
                item["sourceSheet"] = ["nested", item["sheet"]]
            elif offset:
                item["sourceSheet"] = item["sheet"] - offset
        yield title, rows, item


def header_index(rows):
    # This suggestion is for display only. Keep titles, blank rows and footers too.
    first = None
    for i, row in enumerate(rows[:32]):
        populated = [v for v in row if v]
        if populated and first is None:
            first = i
        if len(populated) >= 2:
            return i
    return first or 0


def describe(title, kind, rows, origin, source):
    if not rows or not origin:
        return {}
    header = origin.get("header", header_index(rows))
    width = max(map(len, rows))
    if not width:
        return {}
    table = dict(origin, header=header, columns=width, rows=len(rows),
                 inferred=kind == "Archive only",
                 populated=sum(sum(bool(v) for v in row) for row in rows))
    if source:
        from connectors import XERO
        from qbo_migration import PROVIDER
        xero = "tenantId" in source
        scope = (XERO if xero else PROVIDER, source["tenantId"] if xero else source["realm"],
                 source.get("environment"), kind)
        if table["inferred"]:
            scope += (title.casefold(),)
        table["fields"] = definitions(scope, table, rows)
    return {"table": table}


def stable(*parts):
    return uuid5(NAMESPACE_URL, json.dumps(parts, ensure_ascii=False)).hex


def source_sheet(table):
    return table.get("sourceSheet", table["sheet"])


def row_id(meta, table, index):
    scope = ("Xero", meta["tenantId"]) if "tenantId" in meta else (
        "QuickBooks", meta["realm"], meta.get("environment")
    )
    return stable(*scope, table["digest"], source_sheet(table), index)


def definitions(scope, table, rows):
    labels = rows[table["header"]]
    counts = Counter()
    populated = Counter(j for i, row in enumerate(rows) if i > table["header"]
                        for j, value in enumerate(row) if value)
    result = []
    for i in range(table["columns"]):
        label = labels[i] if i < len(labels) else ""
        name = label.strip().casefold()
        counts[name] += 1
        result.append(dict(
            id=stable(*scope, name, counts[name]), column=i + 1,
            label=label, occurrence=counts[name], print=False,
            populated=populated[i],
        ))
    return result


def inspect(db, key, provider, index, *, page=0, search="", column=0, export=False, unmatched=False, source_row=None):
    from capture import verified_files
    from connectors import XERO
    from qbo_files import original
    from xero_files import download

    xero = provider == XERO
    path = "tenant.json" if xero else "source.json"
    meta = json.loads(dict(verified_files(db, key, provider, only={path}))[path])
    review = meta.get("fileReview", {})
    reports = review.get("reports", [])
    require(review.get("manual") and not review.get("storageOnly") and 0 <= index < len(reports),
            "Choose a saved manual report.")
    report = reports[index]
    table = report.get("table")
    require(table and page >= 0 and 0 <= column <= table["columns"] and len(search) <= 256,
            "Choose a valid table and column.")
    digest = table["digest"]
    raw, _ = (download if xero else original)(db, key, digest)
    require(any(f["sha256"] == digest and f["name"] == table["upload"]
                for f in review["originals"]), "Source upload mismatch.")
    for ordinal, (title, rows) in enumerate(tables([(table["upload"], raw)], preserve_text=True, strict=table.get("strict"), meta=meta)):
        if ordinal == table["sheet"]:
            break
    else:
        raise ValueError("Source sheet not found.")
    require(title == report["file"] and len(rows) == table["rows"]
            and max(map(len, rows), default=0) == table["columns"]
            and 0 <= table["header"] < len(rows), "Source layout changed. Keep the original.")
    if source_row is not None:
        require(0 <= source_row < len(rows), "Unknown source row.")
        return rows[source_row]
    fields = table["fields"]
    result = dict(capture=key, report=index, file=title, source=digest, sheet=ordinal,
                  headerRow=table["header"] + 1, inferred=table["inferred"], fields=fields)
    from .reconciliation import row_info
    parsed = set(table.get("parsedRows", []))
    def record(i, row):
        info = row_info(review, index, table, i)
        if i in parsed and info["status"]=="Source only":
            info["status"]="Parsed"
        return dict(id=row_id(meta, table, i), row=i + 1, values=row, **info)
    if export:
        # Stream rows so a large workbook does not require a second in-memory copy.
        def chunks():
            yield json.dumps(result, ensure_ascii=False)[:-1] + ', "records":['
            for i, row in enumerate(rows):
                yield ("," if i else "") + json.dumps(record(i, row), ensure_ascii=False)
            yield "]}"
        return chunks()
    query = search.strip().casefold()
    found = []
    matches = 0
    size = 40
    for i, row in enumerate(rows):
        if i == table["header"]:
            continue
        if unmatched and row_info(review,index,table,i)["status"] != "Unmatched":
            continue
        edits = review.get("changes", {}).get(row_id(meta,table,i), {}).get("values", {}) if review.get("changes") else {}
        if query and edits:
            effective = [edits.get(f["id"], row[j] if j<len(row) else "") for j,f in enumerate(fields)]
        else:
            effective = row
        cells = effective[column-1:column] if column else effective
        if query and not any(query in cell.casefold() for cell in cells):
            continue
        if page * size <= matches < (page + 1) * size:
            found.append(record(i, row))
        matches += 1
    return dict(result, records=found, matches=matches, pageSize=size)


def remember(groups, reports, rows):
    """Collect explicit source references only. Never match by name, amount or position."""
    from qbo_reports import token
    report = reports[-1]
    table = report.get("table")
    if not table or not table["inferred"]:
        return
    keys = {"invoiceid": "Invoice", "billid": "Bill", "transactionid": "Transaction",
            "txnid": "Transaction", "paymentid": "Payment", "billpaymentid": "BillPayment"}
    header = rows[table["header"]]
    positions = [(i, keys[token(v)]) for i, v in enumerate(header) if token(v) in keys]
    if positions:
        groups.setdefault("_references", []).append(dict(
            report=report, index=len(reports)-1, positions=positions, rows=rows))


def connect(groups, meta, targets):
    """Link extra values to an existing document while retaining repeated rows and fields."""
    xero = "tenantId" in meta
    company = meta["tenantId"] if xero else meta["realm"]
    for entry in groups.get("_references", []):
        report = entry["report"]
        table, rows = report["table"], entry["rows"]
        fields = table["fields"]
        refs = dict(entry["positions"])
        entry["summary"] = dict(report=entry["index"], linked=0, unmatched=0)
        for i in range(table["header"]+1, len(rows)):
            row = rows[i]
            if not any(row):
                continue
            supplied = [(kind, row[j]) for j, kind in refs.items() if j < len(row) and row[j]]
            candidates = [targets.get(pair) for pair in supplied]
            if not candidates or not candidates[0] or not all(x is candidates[0] for x in candidates):
                entry["summary"]["unmatched"] += 1
                continue
            extras = []
            for j, value in enumerate(row):
                if not value or j in refs:
                    continue
                field = fields[j]
                name = field["label"] or f"Column {j+1}"
                extras.append(dict(Name=name, Type="StringType", StringValue=original(value),
                                   OwnBookOrigin=dict(provider="Xero" if xero else "QuickBooks",
                                                      company=company, columnId=field["id"])))
            candidates[0].setdefault("ReportFieldLines", []).append(dict(
                file=report["file"], row=i+1, source=table["digest"], sheet=table["sheet"],
                rowId=row_id(meta, table, i), CustomField=extras))
            entry["summary"]["linked"] += 1


def summaries(groups):
    return [e["summary"] for e in groups.get("_references", []) if "summary" in e]
