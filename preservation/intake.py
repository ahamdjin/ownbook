"""Shared manual report intake for preview, corrections, verification and replay."""

import re

from company_sources import tenant_id
from migration import calendar_day, require
from .bank_history import read as read_bank
from .evidence import bind
from .integrity import heading
from .manual import normalize_dates
from .mapping import apply_fields, duplicate, mapped_rows, prepare, register
from .periods import collect
from .reader import report_title
from .reference_fields import version
from .report_fields import describe, indexed_tables


def upload_request(db, payload, provider):
    from saved_uploads import resolve

    require(isinstance(payload, dict), "Choose an import.")
    require(payload.get("confirmed") is True, "Confirm the company and import details.")
    require(type(payload.get("storageOnly", False)) is bool, "Choose a valid import mode.")
    key = payload.get("capture")
    require(key is None or isinstance(key, str) and bool(key), "Choose a saved backup.")
    replacement = payload.get("replaceOriginal")
    if replacement is not None:
        require(key and isinstance(replacement, str) and re.fullmatch(r"[0-9a-f]{64}", replacement),
                "Select an original from a saved file import.")
    if key:
        require(not payload.get("storageOnly"), "Start a separate backup to store originals only.")
        require(re.fullmatch("[0-9a-f]{64}", key)
                and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='captures'").fetchone()
                and db.execute("SELECT 1 FROM captures WHERE id=? AND repo=?", (key, provider)).fetchone(),
                "Choose a saved import from the same provider.")
    request = dict(payload)
    for field in ("from", "through"):
        value = request.get(field)
        if value is not None and value != "":
            request[field] = calendar_day(value)
    if request.get("from") and request.get("through"):
        require(request["from"] <= request["through"], "Check the import dates.")
    return resolve(db, request, provider)


def prepare_capture(db, meta, payload, *, manual, decisions):
    """Keep company binding and versioned interpretation identical on either path."""
    from .integrity import configure as checks_config
    from .mapping import configure

    require(not meta.get("fileReview", {}).get("storageOnly"), "Start a new import to read reports.")
    if payload.get("capture"):
        # Older clients send an empty ID and a placeholder environment on append.
        identifier = payload.get("companyId")
        if "companyId" in payload and identifier != "":
            require(isinstance(identifier, str), "Check the company ID.")
            if "tenantId" in meta:
                matches = tenant_id(identifier.strip()) == tenant_id(meta["tenantId"])
            else:
                matches = identifier.strip() == str(meta.get("realm"))
            require(matches, "These files specify a different company ID.")
        if "realm" in meta and identifier != "" and "companyType" in payload:
            require(payload["companyType"] == meta.get("environment"),
                    "These files specify a different QuickBooks environment.")
        # Appending originals must not reinterpret the files already saved.
        if manual:
            for field in ("from", "through", "fiscalStartMonth", "dateOrder"):
                value = payload.get(field)
                if value is not None and value != "":
                    # Legacy append forms submitted MDY even for a saved DMY import.
                    if field == "dateOrder" and identifier == "" and value == "MDY":
                        continue
                    saved = meta.get(field, {"dateOrder": "MDY", "fiscalStartMonth": 1}.get(field))
                    require(type(value) is type(saved) and value == saved,
                            "Use the saved reporting period and date format or start a new import.")
    elif manual:
        meta["manualFields"] = 4
        configure(db, meta)
        if decisions is not None:
            meta["mapping"] = decisions
        if not payload.get("storageOnly"):
            meta["dateOrder"] = payload.get("dateOrder", "MDY")
            require(meta["dateOrder"] in ("DMY", "MDY"), "Choose a valid date format.")
    if manual and meta.get("manualFields") == 4:
        checks_config(meta, payload)


def read_reports(blobs, meta, groups, *, classify, accept, custom, date_order,
                 xero=False, check_header=None):
    """Providers classify their schema and enforce which report batches may coexist.

    Keep raw rows for audit and corrections. The working rows share one heading
    selection and validation order across financial reports and bank statements.
    """
    reports, fingerprints = [], {}
    strict = (meta or {}).get("evidenceVersion")
    for title, rows, origin in indexed_tables(
        blobs, custom == 4, strict=strict, csv_checks=(meta or {}).get("csvChecks", False), meta=meta
    ):
        if check_header:
            check_header(rows, meta, title)
        collect(groups, title, rows, meta)
        prepare(meta, title, rows, origin)
        effective = mapped_rows(meta, rows, origin)
        label = report_title(title, meta)
        kind, records = classify(label, effective, origin)
        if kind == "Archive only" and (meta or {}).get("importChecks") == 2:
            bank_rows = effective if version(origin) >= 3 else rows
            kind, records = read_bank(label, bank_rows, origin, strict=strict, xero=xero)
        bind(groups, meta, title, rows, origin, kind, records)
        heading(groups, meta, title, rows, kind, origin.get("header", 0))

        index = len(reports)
        repeated = duplicate(origin, rows, kind, fingerprints, index)
        if not repeated and kind != "Archive only":
            normalize_dates(records, date_order, title)
            accept(kind, records, rows, index)
            groups.setdefault(kind, []).extend(records)

        table = describe(title, kind, rows, origin, meta)
        reports.append(dict(file=title, kind=kind, rows=0 if repeated else len(records), **table))
        if not repeated:
            apply_fields(meta, reports[-1], records, rows)
            register(groups, reports, rows, meta, origin)
    if version(meta) >= 10:
        from .connections import check_products
        check_products(groups)
    return groups, reports
