"""Read-only access to verified local migration evidence, including unmapped captures."""

import hashlib
import re
import json

from preservation import balances, by_id, changes, fields as archived_fields, links, reports as report_trace
import source_forms
import migration_extras
import source_snapshots
import qbo_aging
import qbo_deposits
import qbo_outcomes
import source_documents
from capture import APPLICATION, verified_files
from connectors import XERO
from migration import require
from qbo_migration import LISTS, PROVIDER, TXNS, filename
from source_categories import QBO_LISTS, directory, label

PROVIDERS = {PROVIDER: "QuickBooks Online", XERO: "Xero"}


def provider(db, key):
    row = db.execute("SELECT repo FROM captures WHERE id=?", (key,)).fetchone()
    require(row and row[0] in PROVIDERS, "Unsupported archive provider")
    return row[0]


LABELS = {
    "tenant": "Organisation details",
    "latest": "Export checkpoints",
    "documents": "File inventory",
    "account": "Chart of accounts",
    "customer": "Customers",
    "vendor": "Vendors",
    "invoice": "Invoices",
    "bill": "Bills",
    "payment": "Payments",
    "bill_payment": "Bill payments",
    "journal_report": "Journal report",
    "general_ledger": "General ledger",
    "company_info": "Company information",
    "source": "Capture details",
    "purchase": "Expenses",
    "sales_receipt": "Sales receipts",
}


def closing_trial_verified(controls, meta, capture):
    """Report a matched closing trial for this exact verified snapshot.

    File imports reconcile each supplied trial in normalize() before creating
    the snapshot. The API flag additionally requires opening checkpoint proof,
    so never write this display result into the stored conversion controls.
    """
    source = controls.get("qbo", controls.get("xero", {}))
    if source.get("capture") != capture:
        return False
    if meta.get("profile") != "qbo-files-v1":
        return bool(source.get("trialVerified"))
    review = meta.get("fileReview") or {}
    return bool(
        "qbo" in controls and review.get("manual")
        and not review.get("blocked") and not review.get("storageOnly")
        and any(
            report.get("kind") == "TrialBalance" and report.get("rows", 0) > 0
            for report in review.get("reports", [])
        )
    )


def captures(db):
    has_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='captures'"
    ).fetchone()
    if not has_table:
        return []
    return db.execute(
        "SELECT id,captured FROM captures WHERE repo IN (?,?) ORDER BY captured DESC, rowid DESC",
        (PROVIDER, XERO),
    ).fetchall()


def transaction_files(db, key):
    names = {filename(kind) for kind in (*TXNS, "InventoryAdjustment")}
    return dict(verified_files(db, key, PROVIDER, only=names))


def transaction_summary(db, key, files):
    # Only the local, reopened workspace check can grant these statuses.
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace_checks'"
    ).fetchone():
        return None
    saved = db.execute(
        """SELECT s.id,s.adapter,s.journal,s.controls FROM workspace_checks w
        JOIN sources s ON w.snapshot=s.id JOIN results r ON s.id=r.id
        WHERE w.capture=? AND w.version=1 AND r.error IS NULL""",
        (key,),
    ).fetchone()
    if not saved:
        return None
    # For searches, read back the exact journal checked when the temporary
    # book reopened. Avoid replaying every report or reloading every PDF.
    # checked_receipt still repeats archive.read on every ZIP export.
    import archive
    from migration import parse

    snapshot, adapter, journal, control = saved
    require(
        archive.digest(adapter, journal, control) == snapshot,
        "Snapshot changed after verification",
    )
    controls = json.loads(control)
    require(controls["qbo"]["capture"] == key, "Snapshot and archive disagree")
    return qbo_outcomes.transaction_index(
        files,
        controls,
        ((r[1], r[3], r[2]) for r in parse(journal, adapter)),
        include_posted=False,
    )


def review(db, key, file="", search="", page=0, record=0, *, include_outcomes=True, field_entries=False, link_entries=False):
    require(page >= 0 and len(search) <= 256, "Invalid search")
    repo = provider(db, key)
    xero = repo == XERO
    files, raw_reports = report_trace.for_archive(db, key, repo)
    info = json.loads(files.get("tenant.json" if xero else "source.json", b"{}"))
    full = not xero and info.get("profile") == "qbo-backup-v2"
    from qbo_backup import CHECKPOINTS, CORE, ENTITIES_ALL, GAPS, REPORTS_ALL

    missing = []
    periods = {}
    if xero:
        from xerotrust.export import EXPORTS

        names = {}
        for kind, export in EXPORTS.items():
            if export.file_name:
                names[export.file_name] = kind
                continue
            base = export.files.split("*", 1)[0]
            pattern = rf"{re.escape(base)}-(\d{{4}}(?:-\d{{2}}){{0,2}})\.jsonl"
            names[base + ".jsonl"] = kind
            for path in sorted(files):
                if match := re.fullmatch(pattern, path):
                    periods[path] = match[1]
                    names[path] = kind
        limitations = [
            "USD exports with journals can be checked for activity and open documents. Compare closing balances separately with Xero.",
            "An absent file can mean no records or an unavailable category. Check the source organisation.",
            "This connector does not include attachment files or financial reports.",
        ]
    else:
        expected = [
            filename(k)
            for k in (*LISTS, *TXNS, "CompanyInfo", "GeneralLedger", "JournalReport")
        ] + ["source.json"]
        missing = [name for name in expected if name not in files]
        standard = [*ENTITIES_ALL, *REPORTS_ALL, "OpeningTrialBalance"]
        if full and "historyFrom" in info:
            standard.append("HistoryTrialBalance")
        if info.get("changeCheck"):
            standard.append(changes.NAME)
        names = {filename(k): k for k in standard}
        for key_name in (*info.get("datasets", {}), *info.get("counts", {})):
            names.setdefault(filename(key_name), key_name)
        limitations = (
            info.get("limitations", GAPS)
            if full
            else [
                "Limited export. File contents, rendered PDFs and starting balances were not requested."
            ]
        )
    # Manual Xero credits are carried by invoice and bill rows. An absent
    # API collection is not evidence that a CSV category failed to import.
    if xero:
        from xero_files import PROFILE
        if info.get("profile") == PROFILE:
            split_names = {names[path] for path in periods}
            names = {path: kind for path, kind in names.items() if path in files or kind in split_names}
            limitations = ["Compare the uploaded reports and closing balances with Xero. Original files are preserved in the backup."]
    elif info.get("profile") == "qbo-files-v1":
        missing = []
        limitations = ["File import. Review the report list and compare open invoices and bills with QuickBooks. Original files are preserved in the backup."]
        names = {k:v for k,v in names.items() if k in files}
    additional = {
        path
        for path, kind in names.items()
        if info.get("datasets", {}).get(kind, {}).get("sourceName")
    }
    counts = {}
    categories = []
    for path, blob in files.items():
        stem = path.rsplit(".", 1)[0]
        if path.endswith(".jsonl") and path != "documents.jsonl":
            if path not in names:
                additional.add(path)
            names.setdefault(path, stem)
        counts[path] = len(blob.splitlines()) if path.endswith(".jsonl") else 1
        source_name = (
            info.get("datasets", {}).get(names.get(path), {}).get("sourceName")
        )
        title = (
            label(source_name or names[path])
            if path in names
            else LABELS.get(stem, label(stem))
        )
        if path in periods:
            title += " · " + periods[path]
        categories.append(dict(file=path, label=title, count=counts[path]))
    categories.sort(key=lambda x: (not x["count"], x["label"]))
    for kind, count in info.get("counts", {}).items():
        if filename(kind) in counts:
            require(
                counts[filename(kind)] == count, "Record count mismatch for " + kind
            )
    coverage = []
    # XeroTrust can split a single endpoint into daily, monthly or annual files.
    split = {}
    for path in periods:
        split.setdefault(names[path], []).append(path)
    for path, name in names.items():
        if path in periods:
            continue
        parts = ([path] if path in counts else []) + split.get(name, [])
        count = sum(counts[f] for f in parts) if parts else None
        meta = info.get("datasets", {}).get(name, {})
        absent = "No file" if xero else "not requested"
        state = meta.get("state", "saved" if parts else absent)
        if not parts and state != absent:
            state = "missing"
            if path not in missing:
                missing.append(path)
        if xero and name in info.get("failedCategories", []):
            state = "unavailable"
        if not xero and name in (changes.NAME, links.NAME, "PageVariants"):
            use = "Archive only"
        elif xero:
            use = "Archive only" if parts else "Check in Xero"
            if state == "unavailable":
                use = "Check in Xero"
            elif parts and name in {"Accounts","Journals","Contacts","Invoices","Payments","Items"}:
                use = "Check for import"
        elif name == "InventoryAdjustment" and count:
            use = "Matched values only"
        elif state != "saved":
            use = "Review" if state != "not requested" else "Outside scope"
        elif name in (
            "Invoice",
            "Payment",
            "Bill",
            "BillPayment",
            "CreditMemo",
            "VendorCredit",
        ):
            use = "Document and ledger"
        elif name in source_forms.TYPES:
            use = "Nonposting form"
        elif full and name in ("Employee", "TimeActivity", "Term") and migration_extras.enabled():
            use = "Draft payment terms" if name == "Term" else "Read-only snapshot"
        elif name in TXNS:
            use = "Transactions"
        elif name in CORE or name in CHECKPOINTS or name == "TrialBalance":
            use = "Ledger input"
        elif name == "Item":
            use = "Product mapping"
        else:
            use = "Archive only"
        report = not xero and (
            name in REPORTS_ALL or name in CHECKPOINTS or meta.get("kind") == "report"
        )
        evidence = {}
        if meta.get("repeatedRows"):
            evidence["repeatedRows"] = meta["repeatedRows"]
        if report and info.get("reportWindows") and meta:
            trace = report_trace.inspect(name, meta, files, raw_reports)
            evidence["reportEvidence"] = trace
            if not trace["consistent"]:
                state = "unverified"
                use = "Review"
                meta = dict(meta, errors=[*meta.get("errors",[]),
                    dict(reason="This report copy could not be matched to its original responses. Check the ZIP before relying on it.")])
        coverage.append(
            dict(
                **evidence,
                **({"sourceName": meta["sourceName"]} if "sourceName" in meta else {}),
                name=name,
                label=label(meta.get("sourceName") or name),
                file=parts[0] if parts else None,
                files=parts,
                kind="report" if report else "entity" if xero else {changes.NAME:"changes", links.NAME:"linked", "PageVariants":"variant"}.get(name,"entity"),
                state=state,
                count=count,
                sourceCount=meta.get("sourceCount"),
                **(
                    dict(discovery=meta["discovery"], discoverySummary=by_id.summary(meta["discovery"]))
                    if name in by_id.KINDS and not xero and meta.get("discovery") and "saved" in meta["discovery"]
                    else {}
                ),
                countMethod=meta.get("countMethod"),
                use=use,
                errors=meta.get("errors", []),
                warnings=meta.get("warnings", []),
                **(
                    {"windows": meta["windows"]} if report and "windows" in meta else {}
                ),
            )
        )
    if link_entries is True:
        return [] if xero else links.index(files, coverage, keep=True)[1]
    docs = source_documents.index(db, key, files) if full else []
    conflict = None
    if (
        full
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='aging_conflicts'"
        ).fetchone()
    ):
        row = db.execute(
            "SELECT result FROM aging_conflicts WHERE capture=?", (key,)
        ).fetchone()
        if row:
            conflict = json.loads(row[0])
    receipt = dict(
        application=APPLICATION,
        agingConflict=conflict,
        capture=key,
        company=info.get("company"),
        provider=PROVIDERS[repo],
        profile=info.get("profile","xerotrust") if xero else info.get("profile", "entity-only"),
        full=full,
        fileReview=info.get("fileReview"),
        incompleteRecords=bool(info.get("incompleteRecords")),
        fileRecovery=info.get("fileRecovery") if full else None,
        period=[info.get("from"), info.get("through")],
        historyFrom=info.get("historyFrom"),
        coverage=coverage,
        categories=directory(
            files,
            {
                path: info.get("datasets", {}).get(kind, {}).get("sourceName") or kind
                for path, kind in names.items()
            },
            xero,
            additional,
        ),
        documents=info.get("documents"),
        documentIndex=docs,
        documentCoverage=source_documents.coverage(docs),
        documentErrors=[r for r in docs if r["state"] == "unavailable"],
        limitations=limitations,
        missing=missing,
        integrity="Stored file hashes verified",
        verifiedFiles=db.execute(
            "SELECT COUNT(*) FROM artifacts WHERE capture=?", (key,)
        ).fetchone()[0],
        scope="Check the organisation’s accounts and tracking categories before using this archive."
        if xero
        else "Mapping describes supported use after conversion. No proof of a complete company transfer.",
    )
    if not xero:
        from preservation.coverage import annotate
        if full:
            from preservation import supplements
            receipt["relatedRecords"] = annotate(files, coverage)
            receipt["supplements"] = supplements.read(db, key)
            receipt.update(migration_extras.preview(files, info, raw_reports))
        link_summary, entries = links.index(files, coverage, keep=isinstance(link_entries, list))
        receipt["recordLinks"] = link_summary
        if isinstance(link_entries, list):
            link_entries.extend(entries)
        check = changes.compare(files,info)
        if check:
            receipt["recentChanges"] = check
            if check["conflicts"]:
                entry = next(r for r in coverage if r["name"] == changes.NAME)
                entry["warnings"] = [*entry["warnings"], dict(reason=f'{len(check["conflicts"])} recent change(s) disagree with the main lists. Review and back up again.')]
        summary, values = archived_fields.index(files, coverage, info.get("datasets", {}))
        receipt["customFields"] = summary
        if field_entries is True:
            return values
        if isinstance(field_entries,list):
            field_entries.extend(values)
    elif field_entries:
        return []
    if full and include_outcomes:
        try:
            receipt["transactionIndex"] = transaction_summary(db, key, files)
            if receipt["transactionIndex"] is not None:
                receipt["balanceProof"] = balances.read(db, key)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            receipt["verificationWarning"] = (
                "Transaction status could not be rechecked. Keep the original archive and verify it again."
            )
    if not file:
        file = next(
            (
                n
                for n in ("invoice.jsonl", "invoices.jsonl", "accounts.jsonl")
                if counts.get(n)
            ),
            categories[0]["file"],
        )
    require(file in files, "Unknown source file")
    text = files[file].decode("utf-8")
    lines = text.splitlines() if file.endswith(".jsonl") else [text]
    term = search.strip().casefold()
    require(
        0 <= record <= len(lines) and (not record or (not term and not page)),
        "Invalid source record",
    )
    matches = (
        [lines[record - 1]]
        if record
        else [line for line in lines if term in line.casefold()]
    )
    return dict(
        receipt=receipt,
        files=categories,
        file=file,
        missing=missing,
        period=[info.get("from"), info.get("through")],
        total=len(matches),
        record=record,
        rows=matches[page * 30 : (page + 1) * 30],
        page=page,
    )


def enrich(db, controls):
    """Preserve document attributes without changing the immutable journal or controls."""
    if "xero" in controls:
        from xero_migration import translate
        return translate(db, controls["xero"]["capture"])[2]
    key = controls.get("qbo", {}).get("capture")
    if not key:
        return {}
    files, raw_reports = report_trace.for_archive(db, key, PROVIDER)
    result = {
        k: {
            str(r["Id"]): r
            for r in map(json.loads, files[filename(k)].splitlines())
            if r.get("Id") is not None
        }
        for k in dict.fromkeys((*LISTS, *TXNS, *QBO_LISTS, "InventoryAdjustment"))
        if filename(k) in files
    }

    meta = json.loads(files.get("source.json", b"{}"))
    if meta.get("fileReview") and meta.get("profile") == "qbo-backup-v2":
        from qbo_files import enrich as enrich_contacts
        enrich_contacts(db, key, files, meta, result)
    if controls["qbo"].get("trialVerified"):
        result["_checkpoints"] = balances.checkpoints(files, meta)
    migration_extras.enrich(result, files, meta, raw_reports, controls["qbo"].get("trialVerified"))
    result["_fieldLabels"] = archived_fields.preference_labels(
        map(json.loads, files.get(filename("Preferences"), b"").splitlines())
    )
    result["_forms"] = [
        (kind, raw)
        for kind in source_forms.TYPES
        for raw in map(json.loads, files.get(filename(kind), b"").splitlines())
        if isinstance(raw, dict)
    ]
    result["_through"] = controls["through"]
    result["_complete"] = {
        name
        for name, info in meta.get("datasets", {}).items()
        if info.get("state") == "saved"
    }
    return result


def copy_documents(db, controls, conn):
    """Keep supported source files with the destination book, keyed by entity and ID."""
    from collections import defaultdict

    import invoicing

    key = controls.get("qbo", {}).get("capture")
    refs = defaultdict(list)
    if not key:
        return refs
    row = db.execute(
        "SELECT payload FROM artifacts WHERE capture=? AND file='documents.jsonl'",
        (key,),
    ).fetchone()
    if not row:
        return refs
    for line in row[0].splitlines():
        item = json.loads(line)
        if item["state"] != "saved":
            continue
        refs[source_documents.path_for(item)].extend(
            (kind, uid, item) for kind, uid in source_documents.targets(item)
        )
    mapped = defaultdict(list)
    invoicing.install(conn)
    for path, body in verified_files(db, key, PROVIDER):
        if path not in refs:
            continue
        sha = hashlib.sha256(body).hexdigest()
        mime = invoicing.source_mime(body)
        if not mime:
            continue
        conn.exec_driver_sql(
            "INSERT OR IGNORE INTO invoice_files VALUES(?,?,?)", (sha, mime, body)
        )
        for entity, uid, item in refs[path]:
            require(sha == item["sha256"], "Document digest mismatch")
            mapped[entity, uid].append(
                dict(
                    id=sha,
                    mime=mime,
                    name=item["name"],
                    size=len(body),
                    rendered=item["entity"] != "Attachable",
                )
            )
    return mapped


def original_lines(raw):
    """Use original monetary lines only when they explain the total exactly."""
    from decimal import Decimal, InvalidOperation

    lines = []
    try:
        for row in raw.get("Line", []):
            kind = row.get("DetailType")
            if kind in ("DescriptionOnly", "SubTotalLineDetail"):
                continue
            if kind not in (
                "SalesItemLineDetail",
                "ItemBasedExpenseLineDetail",
                "AccountBasedExpenseLineDetail",
                "DiscountLineDetail",
                "GroupLineDetail",
            ):
                return []
            fields = row[kind]
            item = fields.get("ItemRef", {})
            account = fields.get("AccountRef", {})
            value = Decimal(str(row["Amount"]))
            if kind == "DiscountLineDetail":
                value = -abs(value)
            lines.append(
                dict(
                    description=row.get("Description")
                    or item.get("name")
                    or account.get("name")
                    or ("Discount" if kind == "DiscountLineDetail" else "Line item"),
                    qty=fields.get("Qty"),
                    rate=fields.get("UnitPrice"),
                    sourceItem=item.get("value"),
                    amount=str(value),
                )
            )
        tax = Decimal(str((raw.get("TxnTaxDetail") or {}).get("TotalTax", 0)))
        if (
            lines
            and tax
            and sum(Decimal(x["amount"]) for x in lines) + tax
            == Decimal(str(raw["TotalAmt"]))
        ):
            lines.append(dict(description="Tax", amount=str(tax)))
        if lines and sum(Decimal(x["amount"]) for x in lines) == Decimal(
            str(raw["TotalAmt"])
        ):
            return lines
    except (KeyError, TypeError, InvalidOperation, AttributeError):
        pass
    return []


def verify_workspace(db, key, staging):
    """Only list new app imports after reopening a complete disposable working book."""
    import archive
    import credit_groups
    import operations
    import qbo_migration
    import tryton_engine
    from migration import cents

    # Check before invalidating a previously verified backup.
    native = tryton_engine.uses_native_writer(staging)
    if native:
        tryton_engine.cluster.require_book_space(staging)
    db.execute(
        "CREATE TABLE IF NOT EXISTS workspace_checks (capture TEXT PRIMARY KEY, snapshot TEXT NOT NULL REFERENCES sources, version INTEGER NOT NULL)"
    )
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS aging_conflicts(capture TEXT PRIMARY KEY,result TEXT NOT NULL)"
        )
        db.execute("DELETE FROM workspace_checks WHERE capture=?", (key,))
        db.execute("DELETE FROM aging_conflicts WHERE capture=?", (key,))
    try:
        xero = provider(db, key) == XERO
        if xero or native:
            if xero:
                from xero_migration import translate
                journal, controls, _ = translate(db, key)
            else:
                journal, controls = qbo_migration.convert(db, key)
            snapshot = archive.ingest(db, "journal-v1", journal, controls)
            report = {"snapshot": snapshot, "journals": json.loads(controls)["transactions"]}
        else:
            report = qbo_migration.migrate(db, key, staging / "check.sqlite")
    except qbo_aging.Conflict as error:
        with db:
            db.execute(
                "INSERT INTO aging_conflicts VALUES(?,?)",
                (key, json.dumps(error.result)),
            )
        raise
    snapshot = report["snapshot"]
    controls, rows = archive.read(db, snapshot)
    if not xero:
        from qbo_files.checks import movements
        require(movements([row[1:] for row in rows]) ==
                {k: cents(v) for k,v in controls["movement"].items()},
                "QuickBooks account totals differ from the journal")
    transaction_index = {"counts":{"posted":len({r[1] for r in rows})}} if xero else qbo_outcomes.transaction_index(
        transaction_files(db, key),
        controls,
        ((r[1], r[3], r[2]) for r in rows),
        include_posted=False,
    )
    check = {}
    uid = operations.initialize(
        staging, "Migration check", source=(db, snapshot, controls["xero" if xero else "qbo"]["roles"]),
        verification=check, preview=True,
    )
    path = staging / (uid + ".sqlite")
    state = operations.snapshot(path, controls["from"], controls["through"])
    if xero or check.get("engine"):
        from qbo_migration import dollars, migration_report
        debit = sum(r[8] for r in rows)
        credit = sum(r[9] for r in rows)
        require(debit == credit, "Trial balance mismatch")
        report.update(
            engine=check.get("engine", "Python Accounting"), source_lines=len(rows), ledger_postings=sum(len(a["lines"]) for a in state["acts"]),
            accounts=len(controls["movement"]), debits_usd=dollars(debit), credits_usd=dollars(credit),
            beancount_checked=True,
        )
        if xero:
            def outstanding(kind):
                return dollars(sum(cents(d["balance"]) for d in controls["documents"].values()
                                   if d["kind"] == kind))

            report.update(capture=key, provider="Xero", company=controls["company"],
                          open_invoices_usd=outstanding("Invoice"), open_bills_usd=outstanding("Bill"),
                          trialVerified=bool(controls["xero"].get("trialVerified")))
        else:
            report = migration_report(key, controls, report)
    require(
        check["entries"] == len(state["acts"]) == report["journals"],
        "Working transaction count differs from the ledger",
    )
    actual = {row["num"]: row for row in state["acts"]}
    require(
        set(actual) == {r[1] for r in rows}
        and all(actual[r[1]]["day"] == r[2] for r in rows),
        "Reopened transaction IDs or dates differ from the verified journal",
    )
    for number, doc in controls["documents"].items():
        row = actual[number]
        remaining = cents(doc["balance"] if "balance" in doc else doc["unapplied"])
        require(
            row["total"] == cents(doc["amount"]) and row["balance"] == remaining,
            "Reopened document disagrees with source " + number,
        )
    accounts = {a["name"]: a["id"] for a in state["accounts"]}
    if controls.get("manualDetails"):
        from preservation.bank_history import verify as verify_details
        verify_details(state, controls, actual, accounts)
    for uid, proof in controls.get("qbo", {}).get("deposits", {}).items():
        a = actual[uid]
        require(
            a["total"] == cents(proof["amount"])
            and a["detail"].get("deposit") == qbo_deposits.local(proof, accounts),
            "Reopened deposit disagrees with source " + uid,
        )
        for index, part in enumerate(proof["parts"]):
            if "sourceId" not in part:
                continue
            source = actual[part["sourceId"]]
            amount = cents(part["amount"])
            require(
                dict(
                    id=source["id"],
                    index=index,
                    amount=amount,
                    reference=source["detail"].get("sourceRef") or source["num"],
                )
                in a.get("depositLinks", [])
                and dict(id=a["id"], amount=amount) in source.get("depositLinks", []),
                "Reopened deposit link missing for " + uid,
            )
    inventory = controls.get("qbo", {}).get("inventory", {})
    for uid, proof in inventory.get("sales", {}).items():
        activity = actual[uid]
        require(
            activity["total"] == cents(proof["amount"])
            and activity["detail"].get("inventorySale", {}).get("cost")
            == proof["cost"],
            "Reopened inventory sale differs from source " + uid,
        )
    for uid, movement in inventory.get("movements", {}).items():
        activity = actual[uid]
        require(
            activity["total"] == abs(cents(movement["change"]))
            and activity["detail"].get("inventoryMovement") == movement,
            "Reopened inventory movement differs from source " + uid,
        )
    trial = state["reports"]["trial"]
    if projection := controls.get("fiscalProjection"):
        from collections import Counter
        require(Counter({a["name"]: a["net"] for a in trial}) == Counter(projection["trial"]),
                "Reopened trial balance differs from the fiscal year report.")
    totals = {a["name"]: a["journalNet"] for a in trial}
    require(
        all(
            totals.get(name) == cents(value)
            for name, value in controls["movement"].items()
        ),
        "Working account balances differ from journal",
    )
    forms = state["sourceForms"]
    originals = enrich(db, controls)
    if controls.get("manualAudit"):
        from preservation.directory import verify_reopened
        verify_reopened(state, controls, originals, rows)
    source_snapshots.verify_workforce(state, originals)
    for number, activity in actual.items():
        detail = activity["detail"]
        raw = originals.get(detail.get("sourceEntity"), {}).get(number, {})
        expected = archived_fields.line_values(raw.get("Line"))
        require(
            detail.get("sourceLineFields", []) == expected,
            "Reopened line fields differ from QuickBooks for " + number,
        )
    source = originals["_forms"]
    require(
        [(r["kind"], r["raw"]) for r in forms] == source,
        "Reopened estimates or purchase orders differ from the source",
    )
    summary = {
        kind: dict(
            total=len(group),
            eligible=sum("reason" not in form for form in group),
            linked=sum(bool(form["links"]) for form in group),
        )
        for kind in source_forms.TYPES
        if (group := [r for r in forms if r["kind"] == kind])
    }
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS checked_forms (capture TEXT PRIMARY KEY,snapshot TEXT,summary TEXT)"
        )
        db.execute(
            "INSERT OR REPLACE INTO checked_forms VALUES(?,?,?)",
            (key, _form_cache_key(snapshot), json.dumps(summary)),
        )
        if check.get("balanceProof"):
            balances.save(db, key, snapshot, check["balanceProof"])
        db.execute("INSERT INTO workspace_checks VALUES(?,?,1)", (key, snapshot))
    return dict(
        report,
        workingBookVerified=True,
        balanceProof=check.get("balanceProof"),
        transactionCounts=transaction_index["counts"],
        forms=summary,
        stockAtClose=originals.get("_stock"),
        **({"workforce": originals["_workforce"]["summary"]} if "_workforce" in originals else {}),
        credits=credit_groups.summary(controls),
    )


def _form_cache_key(snapshot):
    # A richer draft preview must never appear as eligible in a core-only run.
    return snapshot if migration_extras.enabled() else snapshot + ":core"


def form_summary(db, key, snapshot):
    if (
        snapshot
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='checked_forms'"
        ).fetchone()
    ):
        row = db.execute(
            "SELECT summary FROM checked_forms WHERE capture=? AND snapshot=?",
            (key, _form_cache_key(snapshot)),
        ).fetchone()
        if row:
            return json.loads(row[0])


def checked_receipt(db, key):
    """Rebuild evidence for a previously checked working book. Restore never trusts this summary."""
    import archive
    import credit_groups
    from migration import cents
    from qbo_migration import dollars

    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='workspace_checks'"
    ).fetchone():
        return None
    row = db.execute(
        "SELECT snapshot FROM workspace_checks WHERE capture=? AND version=1", (key,)
    ).fetchone()
    if not row:
        return None
    controls, rows = archive.read(db, row[0])
    require(controls["qbo"]["capture"] == key, "Snapshot and archive disagree")
    docs = controls["documents"]

    def outstanding(kind, field):
        return dollars(sum(cents(d[field]) for d in docs.values() if d["kind"] == kind))

    return dict(
        snapshot=row[0],
        currency=controls["currency"],
        basis=controls["qbo"]["basis"],
        period=[controls["from"], controls["through"]],
        workspaceReopened=True,
        balanceProof=balances.read(db, key, row[0]),
        transactionIndex=qbo_outcomes.transaction_index(
            transaction_files(db, key), controls, ((r[1], r[3], r[2]) for r in rows)
        ),
        forms=form_summary(db, key, row[0]),
        aging=controls["qbo"].get("aging"),
        matchedTrialBalances=controls["qbo"].get("trialVerified", False),
        history=controls["qbo"].get("history"),
        rollovers=controls["qbo"].get("rollovers", []),
        inventory=controls["qbo"].get("inventory"),
        deposits=controls["qbo"].get("deposits",{}),
        ledgerTransactions=controls["transactions"],
        documentCount=len(docs),
        openInvoices=outstanding("Invoice", "balance"),
        openBills=outstanding("Bill", "balance"),
        unappliedPayments=outstanding("Payment", "unapplied"),
        credits=credit_groups.summary(controls),
        creditApplications=controls.get("creditGroups", {}),
        accountMovement=controls["movement"],
        note="At verification time. Later local changes are excluded. Verify again after restoring.",
    )
