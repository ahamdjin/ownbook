"""Local file and combined imports. Archive first, rederive before posting."""

import json
import re
import tempfile
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from capture import restore, verified_files
from preservation.limits import BATCH_FILES, BATCH_BYTES
from preservation.manual import encode, new_originals
from migration import require
from qbo_migration import PROVIDER, filename

from .normalize import directory, journal_rows, normalize, reconcile
from .reader import classify
from preservation.reader import tables

PROFILE = "qbo-files-v1"
INDEX = "quickbooks_exports.jsonl"


def grouped(blobs, meta):
    from preservation.intake import read_reports
    from .checks import report_header

    seen = set()
    custom = meta.get("manualFields", 0)

    def parse(title, rows, origin):
        return classify(title, rows, open_reports=bool(meta.get("openReports")),
                        custom=custom, origin=origin, audit=meta.get("manualAudit"))

    def accept(kind, items, rows, index):
        require(kind not in seen or kind in ("BankReconciliation", "Applications", "Customer", "Vendor", "Item", "Account"),
                "Duplicate report: " + kind + ". Upload a single complete financial report.")
        seen.add(kind)
        require(all(x.get("currency", "USD").upper() == "USD" for x in items),
                "Only USD exports are supported.")
        require(meta.get("evidenceVersion") or not any("cash basis" in str(v).casefold() for row in rows for v in row),
                "Export accrual-basis reports.")

    legacy_header = meta.get("reportVersion") == 2 and meta.get("importChecks") != 2
    return read_reports(blobs, meta, defaultdict(list), classify=parse, accept=accept,
                        custom=custom, date_order=meta.get("dateOrder", "MDY"),
                        check_header=report_header if legacy_header else None)


def encoded_entities(entities):
    return {filename(k): encode(v.values()) for k, v in entities.items() if v}


def company(value):
    require(
        isinstance(value, str) and 0 < len(value.strip()) <= 120,
        "Enter the QuickBooks company name.",
    )
    return value.strip()


def save(db, payload, *, decisions=None):
    from preservation.intake import prepare_capture, upload_request

    payload = upload_request(db, payload, PROVIDER)
    from connectors import store
    from qbo_recovery import writer

    selected = payload.get("capture")
    replace = payload.get("replaceOriginal")
    name = company(payload.get("company"))
    with writer(db), tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "company"
        old = {}
        if selected:
            restore(db, selected, root)
            meta = json.loads((root / "source.json").read_bytes())
            require(
                meta.get("profile") in (PROFILE, "qbo-backup-v2")
                and not meta.get("incompleteRecords"),
                "Choose a complete local QuickBooks capture.",
            )
            require(meta["company"] == name, "Exports must match the selected company.")
            revision = db.execute(
                "SELECT revision FROM captures WHERE id=?", (selected,)
            ).fetchone()[0]
            if (root / INDEX).exists():
                old = {
                    r["sha256"]: r
                    for r in map(json.loads, (root / INDEX).read_bytes().splitlines())
                }
                require(
                    all(
                        isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k)
                        for k in old
                    ),
                    "Invalid original file digest.",
                )
        else:
            root.mkdir()
            revision = PROFILE
            start, end = payload.get("from"), payload.get("through")
            require(start and end, "Choose valid start and end dates.")
            realm = payload.get("companyId")
            meta = {
                "profile": PROFILE,
                "company": name,
                "environment": payload.get("companyType", "production"),
                "realm": realm.strip() if isinstance(realm, str) else realm,
                "from": start,
                "through": end,
            }
            require(
                meta["environment"] in ("production", "sandbox"),
                "Choose a QuickBooks company type.",
            )
            require(
                isinstance(meta["realm"], str)
                and meta["realm"].isascii()
                and meta["realm"].isdigit()
                and len(meta["realm"]) <= 32,
                "Enter the numeric QuickBooks company ID.",
            )
        manual = meta["profile"] == PROFILE
        prepare_capture(db, meta, payload, manual=manual, decisions=decisions)
        if replace is not None:
            require(replace in old, "Select an uploaded original from this backup.")
        if replace is not None and manual:
            require(
                not (root / "supplements").exists(),
                "This backup includes linked supplements. Start a separate import.",
            )
            # Rebuild only from the retained originals, never copy stale generated records.
            # No bytes or metadata are removed from the first capture.
            prior = root
            root = Path(tmp) / "corrected"
            (root / "files").mkdir(parents=True)
            for sha in old:
                if sha != replace:
                    path = "files/" + sha + ".bin"
                    (root / path).write_bytes((prior / path).read_bytes())
        elif replace is not None:
            # Only move the upload in the temporary restore. Preserve API data
            # and any linked supplements, whose chain is revalidated below.
            original = root / "files" / (replace + ".bin")
            require(
                original.is_file()
                and sha256(original.read_bytes()).hexdigest() == replace,
                "The original export could not be verified.",
            )
            original.rename(Path(tmp) / "superseded.bin")
        dest = root / "files"
        dest.mkdir(exist_ok=True)
        entries = {k: v for k, v in old.items() if k != replace}
        inventory = {k: (v["name"], v["bytes"]) for k, v in entries.items()}
        for sha, title, data in new_originals(payload, inventory):
            entries[sha] = {"sha256": sha, "name": title, "bytes": len(data)}
            (dest / (sha + ".bin")).write_bytes(data)
        if entries == old and not (
            manual and meta.get("reportVersion") != 2 and meta["fileReview"].get("blocked")
        ):
            return selected, meta["fileReview"]
        if manual:
            meta["reportVersion"] = 2
        entries = dict(sorted(entries.items()))
        (root / INDEX).write_bytes(encode(entries.values()))
        if payload.get("storageOnly"):
            from preservation.manual import storage_review
            review = storage_review(payload, list(entries.values()))
            meta["fileReview"] = review
            (root / "source.json").write_text(json.dumps(meta, sort_keys=True))
            return store(db, PROVIDER, root, revision=revision), review
        blobs = [
            (r["name"], (dest / (sha + ".bin")).read_bytes())
            for sha, r in entries.items()
        ]
        meta["openReports"] = True
        groups, reports = grouped(blobs, meta)
        if replace is not None:
            from collections import Counter

            before = Counter(r["kind"] for r in meta["fileReview"]["reports"])
            after = Counter(r["kind"] for r in reports)
            require(
                not (before - after),
                "The replacement is missing reports or supporting files from the original. Check the entire upload.",
            )
        review = {
            "reports": reports,
            "manual": manual,
            "originals": list(entries.values()),
        }
        if manual:
            from preservation.manual import field_summary
            review["dateOrder"] = meta.get("dateOrder", "MDY")
            review["customFields"] = field_summary(groups)
            # A partial collection is still recoverable. Never offer it as a book.
            try:
                entities, lines = normalize(groups, meta, review=review)
                if groups.get("_references"):
                    from preservation.report_fields import summaries
                    review["reportLinks"] = summaries(groups)
                review["closingBalances"] = sum(
                    bool(obj.get("ReportSettlement"))
                    for records in entities.values() for obj in records.values()
                )
                from .open_items import check

                review["openChecks"] = check(
                    groups, entities, meta["through"], manual=True, source=meta
                )
                for path, data in encoded_entities(entities).items():
                    (root / path).write_bytes(data)
                review.update(lines=len(lines), transactions=len({x[0] for x in lines}))
            except ValueError as e:
                review["blocked"] = str(e)
                if hasattr(e, "pending"):
                    review["pending"] = e.pending
        else:
            # Keep the API records immutable. A file can cross-check but never duplicate postings.
            review["base"] = meta.get("fileReview", {}).get("base", selected)
            review["checks"] = [
                x
                for x in (
                    "OpenInvoices",
                    "UnpaidBills",
                    "GeneralLedger",
                    "TrialBalance",
                    "Journal",
                    "Account",
                    "Customer",
                    "Vendor",
                )
                if x in groups
            ]
        from preservation.mapping import finish
        finish(review, groups, meta)
        meta["fileReview"] = review
        (root / "source.json").write_text(json.dumps(meta, sort_keys=True))
        if selected and (root / "supplements").exists():
            # Validate the old attachment chain before binding it to the new inventory.
            from capture import identity
            from connectors import inventory
            from preservation import supplements

            doc = supplements.read(db, selected)
            require(doc, "Missing supplemental exports.")
            base = [
                r
                for r in inventory(PROVIDER, root)
                if not r[0].startswith("supplements/")
            ]
            doc["sourceCapture"] = identity(PROVIDER, revision, base)
            (root / supplements.INDEX).write_text(json.dumps(doc, sort_keys=True))
        return store(db, PROVIDER, root, revision=revision), review


def reread(db, key, files, meta):
    index = list(map(json.loads, files[INDEX].splitlines()))
    hashes = {r["sha256"] for r in index}
    require(
        len(hashes) == len(index) <= BATCH_FILES and sum(r["bytes"] for r in index) <= BATCH_BYTES,
        "Invalid export inventory.",
    )
    paths = {"files/" + s + ".bin" for s in hashes}
    data = dict(verified_files(db, key, PROVIDER, only=paths))
    require(
        data.keys() == paths and sum(map(len, data.values())) <= BATCH_BYTES,
        "Missing original exports.",
    )
    original = []
    for r in index:
        blob = data["files/" + r["sha256"] + ".bin"]
        require(
            sha256(blob).hexdigest() == r["sha256"] and len(blob) == r["bytes"],
            "Export checksum failed.",
        )
        original.append((r["name"], blob))
    groups, reports = grouped(original, meta)
    require(reports == meta["fileReview"]["reports"], "Report contents changed.")
    return groups


def manual_input(db, key, files, meta):
    require(
        meta["environment"] in ("production", "sandbox")
        and meta["realm"].isascii()
        and meta["realm"].isdigit(),
        "Invalid file company.",
    )
    from .open_items import check

    require(not meta.get("fileReview", {}).get("storageOnly"), "Archive only. No accounting records were created.")
    groups = reread(db, key, files, meta)
    entities, lines = normalize(groups, meta)
    if groups.get("_projection"):
        meta = dict(meta, _projection=groups["_projection"])
    if meta.get("openReports"):
        checks = check(groups, entities, meta["through"], manual=True, source=meta)
        require(
            checks == meta["fileReview"].get("openChecks"), "Open balances changed."
        )
    require(
        encoded_entities(entities)
        == {n: v for n, v in files.items() if n not in ("source.json", INDEX)},
        "Original exports differ from generated records.",
    )
    return meta, company(meta["company"]), entities, lines


def monetary_rows(records, journal, zero_rows):
    """Omit only rows corroborated as nonposting by the original API report."""
    from .normalize import opening_label, total, where
    from preservation.reader import amount, day
    from qbo_reports import token

    date, kind, uid = "", "", ""
    for r in records:
        if total(r):
            date, kind, uid = "", "", ""
            continue
        if not journal and opening_label(r):
            yield r
            continue
        if r.get("date") and r["date"] != "0-00-00":
            date, kind, uid = day(r["date"]), token(r.get("type", "")), r.get("id", "")
        elif r.get("date") == "0-00-00":
            require(
                journal and date and not r.get("type"),
                where(r) + " has no transaction date.",
            )
        if not any(amount(r.get(k, "")) for k in ("debit", "credit", "amount")):
            if not journal and not r.get("date"):
                yield r
                continue
            if journal and not any(
                r.get(k)
                for k in (
                    "date",
                    "type",
                    "account",
                    "debit",
                    "credit",
                    "amount",
                    "ref",
                    "name",
                    "memo",
                    "id",
                )
            ):
                date, kind, uid = "", "", ""
                continue
            candidates = [
                key
                for key, count in zero_rows.items()
                if count
                and key[:3] == (journal, date, kind)
                and (not (r.get("id") or uid) or key[3] == (r.get("id") or uid))
            ]
            require(
                candidates,
                where(r) + " has no matching zero-value row in the QuickBooks backup.",
            )
            zero_rows[candidates[0]] -= 1
            continue
        yield dict(r, date=date) if journal else r


def crosscheck(groups, controls, rows, zero_rows, *, entities=None):
    from .identities import Identities
    from collections import Counter
    from migration import cents
    from .normalize import compare_postings
    from preservation.reader import amount

    roles = controls["qbo"]["roles"]
    period = (controls["from"], controls["through"])
    expected = identities = None
    if "Journal" in groups or "GeneralLedger" in groups:
        identities = Identities((row[1:] for row in rows), entities=entities)
        expected = Counter({key: len(items) for key, items in identities.source.items()})
    net = {k: cents(v) for k, v in controls["movement"].items()}
    if "GeneralLedger" in groups:
        groups = dict(
            groups,
            GeneralLedger=monetary_rows(groups["GeneralLedger"], False, zero_rows),
        )
    reconcile(groups, roles, period, net, expected, identities)
    if "Journal" in groups:
        details = defaultdict(list)
        for row in monetary_rows(journal_rows(groups["Journal"]), True, zero_rows):
            key = (
                row["date"],
                row.get("account"),
                amount(row.get("debit", "")),
                amount(row.get("credit", "")),
            )
            details[key].append(row)
        exported = Counter({key: len(items) for key, items in details.items()})
        compare_postings(expected, exported, "Journal")
        identities.check(details, "Journal")
    if "Account" in groups:
        from qbo_migration import ROLES

        accounts = directory({"Account": groups["Account"]})[0]["Account"]
        chart = {r["Name"]: ROLES[r["AccountType"]] for r in accounts.values()}
        require(
            all(chart.get(n) == role for n, role in roles.items()),
            "Account List differs from API accounts.",
        )


def enrich(db, key, files, meta, result):
    groups = reread(db, key, files, meta)
    for kind in ("Customer", "Vendor"):
        incoming = directory({kind: groups.get(kind, [])})[0][kind]
        byname = defaultdict(list)
        for record in result.get(kind, {}).values():
            byname[record.get("DisplayName")].append(record)
        for row in incoming.values():
            candidates = byname[row["DisplayName"]]
            if len(candidates) != 1:
                continue
            obj = candidates[0]
            for field in ("PrimaryEmailAddr", "BillAddr"):
                if not obj.get(field) and row.get(field):
                    obj[field] = row[field]


def original(db, key, digest):
    """Only release a user upload listed in this specific backup."""
    from preservation.manual import download_headers as headers_for

    files = dict(verified_files(db, key, PROVIDER, only={INDEX}))
    require(INDEX in files, "No uploaded exports here.")
    row = next(
        (
            r
            for r in map(json.loads, files[INDEX].splitlines())
            if r["sha256"] == digest
        ),
        None,
    )
    require(row and len(digest) == 64, "Unknown original export.")
    name = "files/" + digest + ".bin"
    raw = dict(verified_files(db, key, PROVIDER, only={name})).get(name)
    require(
        raw and len(raw) == row["bytes"] and sha256(raw).hexdigest() == digest,
        "Export checksum failed.",
    )
    return raw, headers_for(row["name"])
