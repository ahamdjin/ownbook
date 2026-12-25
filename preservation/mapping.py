"""Manual import decisions. Rebuild a new immutable capture from verified originals."""

import base64
import json
import re
from collections import Counter
from pathlib import PurePosixPath

from migration import require
from qbo_reports import token

from .reference_fields import ALIASES, match_aliases, match_options, version
from .report_fields import header_index, row_id, source_sheet, stable


FILES = {".pdf", ".jpeg", ".jpg", ".png", ".doc", ".docx", ".tiff", ".webp", ".heic"}


def scope(meta):
    from company_sources import tenant_id
    return stable(
        meta.get("environment"),
        meta.get("realm"),
        tenant_id(meta.get("tenantId")),
        meta.get("company", meta.get("tenantName")),
    )


def configure(db, meta):
    db.execute("""CREATE TABLE IF NOT EXISTS import_rules(
        company TEXT, layout TEXT, rule TEXT, PRIMARY KEY(company,layout))""")
    meta["mapping"] = dict(
        rules={
            k: json.loads(v)
            for k, v in db.execute(
                "SELECT layout,rule FROM import_rules WHERE company=?", (scope(meta),)
            )
        },
        overrides={},
    )


def match_layout(table):
    """Remember a target only for the same heading row and matching columns."""
    return stable(table["layout"], table["header"], [
        (field["label"], field["match"]) for field in table["fields"]
    ])


def column_roles(meta, fields, columns):
    aliases = match_aliases(meta)
    return [role or aliases.get(token(field["label"]), "Field")
            for field, role in zip(fields, columns)]


def clear_stale_targets(meta, reports, layout, rule):
    overrides = meta["mapping"]["overrides"]
    if not overrides:
        return
    for report in reports:
        table = report.get("table", {})
        if not table.get("inferred") or table.get("layout") != layout:
            continue
        fields = table["fields"]
        roles = column_roles(meta, fields, rule["columns"])
        if (table["header"] == rule["header"] and roles == [f["match"] for f in fields]
                and not any(rule.get("native", []))):
            continue
        for index in range(table["header"] + 1, table["rows"]):
            change = overrides.get(row_id(meta, table, index))
            if change and change.get("target") != "skip":
                change["target"] = ""
                change.pop("identity", None)


def padded_heading(row, width):
    return row + [""] * (width - len(row))


def selected_rule(meta, origin):
    if origin.get("ignoreLayoutRule"):
        return {}
    return meta["mapping"]["rules"].get(origin["layout"], {})


def revise(db, payload):
    import qbo_files
    import xero_files
    from capture import verified_files
    from connectors import XERO
    from import_review import provider
    from saved_uploads import metadata

    key = payload.get("revisionOf")
    require(
        isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key),
        "Choose a manual import.",
    )
    repo = provider(db, key)
    meta = metadata(db, key, repo)
    review = meta.get("fileReview", {})
    require(
        review.get("manual") and "mapping" in meta, "Choose a current manual import."
    )
    idx = payload.get("report")
    require(type(idx) is int and 0 <= idx < len(review["reports"]), "Choose a report.")
    report = review["reports"][idx]
    mapping = meta["mapping"]
    table = report.get("table", {})
    layout = table.get("layout")
    rule = None
    if "columns" in payload:
        columns = payload["columns"]
        require(
            layout
            and table["inferred"]
            and isinstance(columns, list)
            and len(columns) == table["columns"]
            and all(
                isinstance(k, str) and (k in match_options(meta) or k in ("", "Field"))
                for k in columns
            ),
            "Choose a valid match column.",
        )
        header = payload.get("header", table["header"])
        require(
            type(header) is int and 0 <= header < table["rows"], "Choose a heading row."
        )
        rule = dict(header=header, columns=columns)
        if header == table["header"]:
            rule["headings"] = [f["label"] for f in table["fields"]]
        else:
            # The suggested layout can be identical when an export drops a
            # banner. Bind a moved header to the verified row the user chose.
            from .report_fields import inspect
            chosen = inspect(db, key, repo, idx, source_row=header)
            rule["headings"] = padded_heading(chosen, table["columns"])
        if payload.get("native"):
            native = payload["native"]
            require(
                isinstance(native, list)
                and len(native) == len(columns)
                and all(
                    isinstance(k, str) and (not k or k in native_options(meta))
                    for k in native
                ),
                "Choose valid accounting headings.",
            )
            rule["native"] = native
        clear_stale_targets(meta, review["reports"], layout, rule)
        mapping["rules"][layout] = rule
    else:
        row = payload.get("row")
        require(
            type(row) is int
            and (
                (table and table["header"] < row < table["rows"])
                or (report.get("attachment") and row == 0)
            ),
            "Choose a detail row or attachment.",
        )
        target = payload.get("target", "")
        require(
            isinstance(target, str)
            and (target in ("", "skip") or target in review.get("targets", {})),
            "Choose an existing record.",
        )
        require(
            table.get("inferred")
            or report.get("attachment")
            or (not target and row in table.get("parsedRows", [])),
            "Only private field values can change.",
        )
        changes = payload.get("values", {})
        require(
            isinstance(changes, dict)
            and all(
                k
                in {
                    f["id"]
                    for f in table.get("fields", [])
                    if table["inferred"] or f.get("editable")
                }
                and isinstance(v, str)
                and len(v) <= 4096
                for k, v in changes.items()
            ),
            "Invalid field edit.",
        )
        uid = row_id(meta, table or report["attachment"], row)
        previous = mapping["overrides"].get(uid, {})
        if "target" not in payload:
            target = previous.get("target", "")
        old_values = previous.get("values", {})
        merged = {**old_values, **changes}
        # Restoring an original cell removes the edit. Compare effective keys,
        # including untouched values sent back by the row editor.
        if table.get("inferred") and (changes or payload.get("remember")):
            from .report_fields import inspect
            from preservation.reader import original
            values = [original(v) for v in inspect(db, key, repo, idx, source_row=row)]
            for pos, field in enumerate(table["fields"]):
                fid = field["id"]
                if merged.get(fid) == (values[pos] if pos < len(values) else ""):
                    merged.pop(fid)
        # The editor resubmits the previous selection. A corrected identifier must
        # be resolved again unless the user explicitly picks a different record.
        if target != "skip" and target == previous.get("target") and any(
            f["match"] != "Field" and f["id"] in changes
            and merged.get(f["id"]) != old_values.get(f["id"])
            for f in table.get("fields", []) if table.get("inferred")
        ):
            target = ""
        change = dict(target=target, values=merged)
        if target and target != "skip":
            identity = review.get("targetIdentities", {}).get(target)
            require(identity, "Reimport the original files before saving a record match.")
            if report.get("attachment") and "attachmentTargets" in review:
                require(target in review["attachmentTargets"], "Choose a transaction for the attachment.")
            change["identity"] = identity
        mapping["overrides"][uid] = change
        if payload.get("remember") is True:
            require(
                table.get("inferred")
                and target in review.get("targets", {})
                and not merged,
                "Reuse a record match separately from value edits.",
            )
            from preservation.reader import text

            # Reuse a decision only for the same input values, never merely a row position.
            if not meta.get("connectionVersion"):
                values = [text(v) for v in values]
            layout = stable("match", match_layout(table), values)
            rule = dict(target=target, identity=change["identity"])
            mapping["rules"][layout] = rule
    originals = review["originals"]
    blobs = dict(
        verified_files(
            db, key, repo, only={"files/" + f["sha256"] + ".bin" for f in originals}
        )
    )
    files = [
        dict(
            name=f["name"],
            data=base64.b64encode(blobs["files/" + f["sha256"] + ".bin"]).decode(),
        )
        for f in originals
    ]
    params = dict(
        files=files,
        confirmed=True,
        company=meta.get("company", meta.get("tenantName")),
        companyId=meta.get("realm", meta.get("tenantId")),
        companyType=meta.get("environment"),
        dateOrder=meta["dateOrder"],
        **{k: meta[k] for k in ("from", "through", "fiscalStartMonth") if k in meta},
    )
    save = xero_files.save if repo == XERO else qbo_files.save
    result = save(db, params, decisions=mapping)
    if (
        rule
        and payload.get("remember") is True
        and not result[1].get("blocked")
        and (
            not rule.get("native") or any(
                candidate.get("layout") == table.get("layout")
                and candidate.get("digest") == table["digest"]
                and source_sheet(candidate) == source_sheet(table)
                and not candidate["inferred"]
                for report in result[1]["reports"] if (candidate := report.get("table"))
            )
        )
    ):
        with db:
            db.execute(
                "INSERT OR REPLACE INTO import_rules VALUES (?,?,?)",
                (scope(meta), layout, json.dumps(rule)),
            )
    return result


def prepare(meta, title, rows, origin):
    if not meta or "mapping" not in meta or not rows:
        return
    # Match only identical source layouts. A changed heading requires a fresh decision.
    h = header_index(rows)
    for i, row in enumerate(rows[:32]):
        if any(token(v) in match_aliases(meta) for v in row) and sum(bool(v) for v in row) >= 2:
            h = i
            break
    layout = stable(title.casefold(), rows[h], max(map(len, rows)))
    rule = meta["mapping"]["rules"].get(layout, {})
    headings = rule.get("headings")
    mismatch = headings and (
        rule["header"] >= len(rows)
        or padded_heading(rows[rule["header"]], len(headings)) != headings
    )
    if mismatch or (version(meta) >= 5 and rule and not headings):
        if version(meta) >= 5:
            # Keep the editable layout key. A new decision must replace the
            # stale one, even when the next export has a different row count.
            origin["ignoreLayoutRule"] = True
        else:
            layout = stable(layout, rows[h], len(rows))
        rule = {}
    if meta.get("connectionVersion"):
        origin["connectionVersion"] = meta["connectionVersion"]
        if version(meta) >= 2:
            origin["dateOrder"] = meta.get("dateOrder", "MDY")
    origin["layout"] = layout
    origin["header"] = rule.get("header", h) if rule.get("header", h) < len(rows) else h


def capture(groups, reports, rows, meta):
    report = reports[-1]
    table = report.get("table")
    if not table or not table.get("inferred"):
        return
    rule = selected_rule(meta, table)
    columns = rule.get("columns", [""] * table["columns"])
    for f, role in zip(table["fields"], column_roles(meta, table["fields"], columns)):
        f["match"] = role
    groups.setdefault("_details", []).append((len(reports) - 1, report, rows))


def finish(review, groups, meta):
    if "mapping" not in meta:
        return
    if not review.get("blocked"):
        review.update(groups.get("_resolution", {}))
    review["matchOptions"] = match_options(meta)
    review["nativeOptions"] = native_options(meta)
    review["changes"] = meta["mapping"]["overrides"]
    totals = Counter(
        values=0, files=len(review["originals"]), reports=len(review["reports"])
    )
    for i, report in enumerate(review["reports"]):
        table = report.get("table")
        if table:
            if "duplicateOf" in table:
                totals["repeatedTables"] += 1
            totals.update(
                tables=1,
                columns=table["columns"],
                rows=table["rows"],
                values=table["populated"],
            )
        else:
            totals["otherFiles"] += 1
        for outcome in review.get("outcomes", {}).get(str(i), {}).values():
            totals[outcome["status"]] += 1
    review["reconciliation"] = dict(totals)


def register(groups, reports, rows, meta, origin):
    if not meta or "mapping" not in meta:
        from .report_fields import remember

        remember(groups, reports, rows)
        return
    if not rows and PurePosixPath(reports[-1]["file"]).suffix.lower() in FILES:
        reports[-1]["attachment"] = origin
        groups.setdefault("_details", []).append(
            (len(reports) - 1, reports[-1], [[reports[-1]["file"]]])
        )
    else:
        capture(groups, reports, rows, meta)


def source_keys(names, values):
    return [
        (ALIASES[token(k)], v)
        for k, v in zip(names, values)
        if v
        and ALIASES.get(token(k))
        in {
            "Account ID",
            "Account code",
            "Customer ID",
            "Vendor ID",
            "Contact ID",
            "Product ID",
            "SKU",
        }
    ]


def duplicate(origin, rows, kind, fingerprints, idx):
    if not origin.get("layout") or kind == "Archive only":
        return False
    if origin.get("strict") == 2:
        from preservation.reader import original
        rows = [[original(v) for v in row] for row in rows]
    fingerprint = stable(kind, rows, origin.get("mappedHeadings")) if version(origin) >= 3 else stable(kind, rows)
    prior = fingerprints.setdefault(fingerprint, idx)
    if prior == idx:
        return False
    origin["duplicateOf"] = prior
    return True


def apply_fields(meta, report, items, rows):
    """Apply private field corrections after parsing. Never rewrite accounting inputs."""
    table = report.get("table")
    if not table or not table.get("layout") or table["inferred"]:
        return
    xero = "tenantId" in meta
    by_row = {}
    for item in items:
        n = int(item["_at"].rsplit(" ", 1)[1] if xero else item["_row"])
        by_row[n - 1] = item
    table["parsedRows"] = sorted(by_row)
    if not meta["mapping"]["overrides"]:
        for pos, label in table.get("customColumns", []):
            table["fields"][pos]["editable"] = True
        return
    changes = {
        i: meta["mapping"]["overrides"].get(row_id(meta, table, i), {}) for i in by_row
    }
    for pos, label in table.get("customColumns", []):
        field = table["fields"][pos]
        field["editable"] = True
        for i, item in by_row.items():
            change = changes[i]
            if field["id"] in change.get("values", {}):
                value = change["values"][field["id"]]
                if value:
                    item.setdefault("_custom", {})[label] = value
                elif item.get("_custom"):
                    item["_custom"].pop(label, None)


def native_options(meta):
    options = provider_options(meta)
    if version(meta) >= 3:
        shared = ["Account", "Reference", "Bank Account", "Cleared", "Statement Date",
                  "Statement Ending Balance", "Payment ID", "Bill Payment ID",
                  "Payment Reference", "Bill Payment Number", "Applied To", "Amount Applied",
                  "Contact ID", "Status"]
        options.extend(k for k in shared if k not in options)
    return options


def provider_options(meta):
    if "tenantId" in meta:
        return [
            "Account Code",
            "Account Name",
            "Account Type",
            "Journal ID",
            "Date",
            "Source",
            "Reference",
            "Invoice Number",
            "Bill Number",
            "Debit",
            "Credit",
            "Contact Name",
            "Due Date",
            "Total",
            "Amount Due",
            "Currency",
            "Email Address",
            "Status",
            "Invoice ID",
            "Contact ID",
            "Line Amount",
            "Line Item ID",
            "Item Code",
            "Item Name",
            "Sales Unit Price",
            "Sales Account",
        ]
    return [
        "Date",
        "Transaction Type",
        "Num",
        "Transaction ID",
        "Customer",
        "Vendor",
        "Name",
        "Description",
        "Account",
        "Debit",
        "Credit",
        "Amount",
        "Account Type",
        "Due Date",
        "Open Balance",
        "Email",
        "Address",
        "Product/Service",
        "Sales Price",
        "Income Account",
        "Invoice Number",
        "Bill Number",
        "Payment No",
        "Amount Applied",
        "Currency",
    ]


def mapped_rows(meta, rows, origin):
    if not origin.get("layout"):
        return rows
    rule = selected_rule(meta, origin)
    if not rule.get("native"):
        return rows
    header = origin["header"]
    names = rule["native"]
    require(
        header < 32
        and len(names) == max(map(len, rows))
        and all(not k or k in native_options(meta) for k in names),
        "Check the report headings.",
    )
    new = list(rows)
    new[header] = [
        k or (rows[header][i] if i < len(rows[header]) else "")
        for i, k in enumerate(names)
    ]
    if version(origin) >= 3:
        origin["mappedHeaderIndex"] = header
    origin["mappedHeadings"] = new[header]
    return new
