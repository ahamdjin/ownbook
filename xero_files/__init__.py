"""Immutable Xero uploads and checks against the existing XeroTrust reader."""

import json
import re
import tempfile
from hashlib import sha256
from pathlib import Path

from capture import verified_files
from connectors import XERO, store
from preservation.limits import BATCH_FILES, BATCH_BYTES
from migration import require
from preservation.manual import encode, new_originals
from qbo_recovery import writer

from .reports import build, match_trial, read

PROFILE = "xero-files-v1"


def originals(files, tenant):
    result = {}
    for record in tenant.get("fileReview", {}).get("originals", []):
        digest = record["sha256"]
        raw = files.get(f"files/{digest}.bin")
        require(
            raw
            and sha256(raw).hexdigest() == digest
            and len(raw) == record["bytes"]
            and digest not in result,
            "Xero upload inventory mismatch.",
        )
        result[digest] = (record["name"], raw)
    require(
        len(result) <= BATCH_FILES and sum(len(v[1]) for v in result.values()) <= BATCH_BYTES
        and len(result) == sum(k.startswith("files/") for k in files),
        "Unlisted Xero uploads.",
    )
    return result


def download(db, key, digest):
    from preservation.manual import download_headers as headers_for

    files = dict(verified_files(db, key, XERO))
    rows = originals(files, json.loads(files["tenant.json"]))
    require(digest in rows, "No such Xero upload.")
    name, raw = rows[digest]
    return raw, headers_for(name)


def generated(groups, tenant):
    return {k + ".jsonl": encode(v) for k, v in build(groups, tenant).items() if v}


def validate(files, tenant, accounts, movement, controls=None):
    uploads = originals(files, tenant)
    if not uploads:
        require(tenant.get("profile") != PROFILE, "Missing Xero files.")
        return False
    review = tenant["fileReview"]
    require(not review.get("blocked"), "Review the Xero reports before continuing.")
    groups, reports = read(uploads.values(), custom=tenant.get("manualFields", 0), source=tenant, date_order=tenant.get("dateOrder", "MDY"))
    require(reports == review["reports"], "Report inventory changed.")
    if tenant.get("profile") == PROFILE:
        derived = {k: v for k, v in files.items() if k.endswith(".jsonl")}
        require(
            derived == generated(groups, tenant),
            "Journal differs from the supplied Xero files.",
        )
        if tenant.get("importChecks") == 2:
            require(review.get("closingDate") == groups["_closing"][1], "Xero closing date differs from reports.")
    if "TrialBalance" in groups:
        match_trial(groups, accounts, movement)
        if controls is not None and groups.get("_projection"):
            controls["fiscalProjection"] = groups["_projection"]
        return True
    return False


def save(db, payload, *, decisions=None):
    from preservation.intake import prepare_capture, upload_request

    payload = upload_request(db, payload, XERO)
    key, replacement = payload.get("capture"), payload.get("replaceOriginal")
    with writer(db), tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        if key:
            files = dict(verified_files(db, key, XERO))
            tenant = json.loads(files["tenant.json"])
            require(
                isinstance(payload.get("company"), str) and payload["company"].strip() == tenant["tenantName"],
                "Check your Xero organisation.",
            )
            existing = originals(files, tenant)
            if tenant.get("profile") != PROFILE:
                for name, raw in files.items():
                    if name != "tenant.json" and "/" not in name:
                        (root / name).write_bytes(raw)
        else:
            require(isinstance(payload.get("company"), str) and isinstance(payload.get("companyId"), str),
                    "Enter the organisation name and a stable ID.")
            name = payload["company"].strip()
            org_id = payload["companyId"].strip()
            require(
                0 < len(name) <= 120 and re.fullmatch(r"[\w-]{1,100}", org_id),
                "Enter the organisation name and a stable ID.",
            )
            from company_sources import tenant_id
            tenant = dict(tenantName=name, tenantId=tenant_id(org_id), profile=PROFILE)
            existing = {}
        manual = tenant.get("profile") == PROFILE
        previous = tenant.get("fileReview", {})
        prepare_capture(db, tenant, payload, manual=manual, decisions=decisions)
        uploads = existing.copy()
        if replacement:
            require(replacement in uploads, "Select a previously uploaded Xero file.")
            del uploads[replacement]
        inventory = {k: (name, len(raw)) for k, (name, raw) in uploads.items()}
        for digest, name, raw in new_originals(payload, inventory):
            uploads[digest] = name, raw
        if uploads == existing:
            return key, previous
        (root / "files").mkdir()
        items = []
        for digest, (name, raw) in sorted(uploads.items()):
            (root / "files" / (digest + ".bin")).write_bytes(raw)
            items.append(dict(name=name, sha256=digest, bytes=len(raw)))
        if payload.get("storageOnly"):
            from preservation.manual import storage_review
            review = storage_review(payload, items)
            tenant["fileReview"] = review
            (root / "organisations.jsonl").write_bytes(encode([{
                "Name": tenant["tenantName"], "OrganisationID": tenant["tenantId"]
            }]))
            (root / "tenant.json").write_text(json.dumps(tenant, sort_keys=True))
            return store(db, XERO, root, revision=PROFILE), review
        groups, reports = read((uploads[k] for k in sorted(uploads)), custom=tenant.get("manualFields", 0), source=tenant, date_order=tenant.get("dateOrder", "MDY"))
        if replacement:
            from collections import Counter

            require(
                not (
                    Counter(r["kind"] for r in previous["reports"])
                    - Counter(r["kind"] for r in reports)
                ),
                "The replacement is missing a report.",
            )
        review = dict(
            manual=manual,
            originals=items,
            reports=reports,
            checks=["TrialBalance"] if "TrialBalance" in groups else [],
        )
        if manual:
            try:
                from preservation.manual import field_summary
                review["dateOrder"] = tenant.get("dateOrder", "MDY")
                review["customFields"] = field_summary(groups)
                records = generated(groups, tenant)
                if tenant.get("importChecks") == 2:
                    review["closingDate"] = groups["_closing"][1]
                if tenant.get("importChecks"):
                    review.update(periodChecks=groups["_periodChecks"], dateChecks="Totals",
                                  allocations=groups["_allocations"])
                    review["batchWarnings"] = [
                        reports[i]["file"] for kind in ("Invoices", "Bills")
                        for i in {row["_batch"] for row in groups.get(kind, [])}
                        if len({(r["party"], r["number"]) for r in groups[kind] if r["_batch"] == i}) == 500
                    ]
                if groups.get("_references"):
                    from preservation.report_fields import summaries
                    review["reportLinks"] = summaries(groups)
                if tenant.get("manualFields") in (3, 4):
                    review["documentCounts"] = [
                        dict(report=kind, rows=len(groups[kind]),
                             documents=len({(r["party"], r["number"]) for r in groups[kind]}))
                        for kind in ("Invoices", "Bills") if groups.get(kind)
                    ]
                for name, raw in records.items():
                    (root / name).write_bytes(raw)
            except ValueError as e:
                review["blocked"] = str(e)
                (root / "organisations.jsonl").write_bytes(
                    encode(
                        [
                            dict(
                                Name=tenant["tenantName"],
                                OrganisationID=tenant["tenantId"],
                                BaseCurrency="USD",
                            )
                        ]
                    )
                )
        from preservation.mapping import finish
        finish(review, groups, tenant)
        tenant["fileReview"] = review
        (root / "tenant.json").write_text(json.dumps(tenant, sort_keys=True))
        return store(db, XERO, root, revision=PROFILE if manual else None), review
