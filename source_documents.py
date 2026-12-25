"""Index QuickBooks files without assuming that every attachment is a file or a posting."""

import hashlib
import json
import re
from urllib.parse import quote

from capture import verified_files
from migration import require
from qbo_migration import PROVIDER, filename
from source_categories import label


def targets(item):
    if item.get("entity") != "Attachable":
        return [(item["entity"], str(item["id"]))]
    refs = item.get("links")
    result = []
    for link in refs if isinstance(refs, list) else [refs]:
        ref = link.get("EntityRef") if isinstance(link, dict) else None
        if (
            isinstance(ref, dict)
            and isinstance(ref.get("type"), str)
            and ref.get("value") is not None
        ):
            result.append((ref["type"], str(ref["value"])))
    return list(dict.fromkeys(result))


def path_for(item):
    suffix = "bin" if item["entity"] == "Attachable" else "pdf"
    sha = item.get("sha256", "")
    require(
        isinstance(sha, str)
        and re.fullmatch("[a-f0-9]{64}", sha)
        and item.get("path") == f"files/{sha}.{suffix}",
        "Invalid document reference",
    )
    return item["path"]


def index(db, key, files):
    from qbo_backup import PDF_TYPES, has_file
    from preservation import links

    docs = list(map(json.loads, files.get("documents.jsonl", b"").splitlines()))
    attached = {str(d["id"]) for d in docs if d["entity"] == "Attachable"}
    # Older snapshots skipped sparse metadata. Surface these without modifying the capture.
    for pos, raw in enumerate(files.get("attachable.jsonl", b"").splitlines(), 1):
        obj = json.loads(raw)
        uid = obj.get("Id")
        if str(uid) in attached:
            continue
        note = bool(obj.get("Note")) and not has_file(obj) and not obj.get("sparse")
        item = dict(
            entity="Attachable",
            id=uid,
            name=obj.get("FileName")
            or ("Note" if note else "Attachment") + " · " + str(uid or pos),
            links=obj.get("AttachableRef"),
            record=pos,
            state="note" if note else "unavailable",
        )
        if not note:
            item["notRequested"] = True
            item["reason"] = "No download recorded. Capture the attachment again."
        docs.append(item)
    # Append inferred gaps after the immutable manifest so download positions stay valid.
    recorded = {(d["entity"], str(d.get("id"))) for d in docs}
    for kind in PDF_TYPES:
        for raw in files.get(filename(kind), b"").splitlines():
            uid = json.loads(raw).get("Id")
            if (kind, str(uid)) not in recorded:
                docs.append(
                    dict(
                        entity=kind,
                        id=uid,
                        name=f"{kind}-{uid}.pdf",
                        state="unavailable",
                        notRequested=True,
                        reason="No PDF request recorded. Back up again to request it.",
                    )
                )
    recovered = list(links.supplemental(files))
    for _, kind, obj in recovered:
        uid = obj["Id"]
        if kind in PDF_TYPES and (kind, uid) not in recorded:
            docs.append(dict(entity=kind, id=uid, name=f"{kind}-{uid}.pdf",
                             state="unavailable", notRequested=True,
                             reason="No PDF request recorded for the recovered record."))
    # These payloads have already passed verified_files during review.
    sizes = {
        name: (size, sha)
        for name, size, sha in db.execute(
            "SELECT file,length(payload),sha256 FROM artifacts WHERE capture=? AND file LIKE 'files/%'",
            (key,),
        )
    }
    needed = {k for d in docs for k in targets(d)}
    refs = {}
    for kind in {k[0] for k in needed}:
        name = filename(kind)
        for pos, raw in enumerate(files.get(name, b"").splitlines(), 1):
            obj = json.loads(raw)
            k = (kind, str(obj.get("Id")))
            if k in needed:
                title = (
                    obj.get("DocNumber")
                    or obj.get("PaymentRefNum")
                    or obj.get("DisplayName")
                    or obj.get("FullyQualifiedName")
                    or obj.get("Name")
                )
                refs[k] = (
                    dict(file=name, record=pos, title=str(title or ""))
                    if k not in refs
                    else {}
                )
    for pos, kind, obj in recovered:
        k = kind, obj["Id"]
        if k in needed:
            refs[k] = (dict(file=links.FILE, record=pos, title=links.title(obj)) if k not in refs else {})
    rows = []
    for pos, d in enumerate(docs, 1):
        state = d.get("state")
        if state == "saved":
            path = path_for(d)
            require(
                sizes.get(path) == (d.get("size"), d["sha256"]),
                "Missing or inconsistent document file",
            )
        rows.append(
            dict(
                index=pos,
                entity=d["entity"],
                sourceId=d.get("id"),
                name=d.get("name") or "Attachment " + str(pos),
                state=state,
                record=d.get("record"),
                size=d.get("size"),
                sha256=d.get("sha256"),
                reason=d.get("reason"),
                notRequested=d.get("notRequested", False),
                refreshed=d.get("refreshed", False),
                links=[
                    dict(entity=k, id=uid, group=label(k), **refs.get((k, uid), {}))
                    for k, uid in targets(d)
                ],
            )
        )
    return rows


def coverage(rows):
    counts = {}
    for row in rows:
        if row["state"] == "note":
            continue
        group = counts.setdefault(
            row["entity"], dict(saved=0, unavailable=0, notRequested=0)
        )
        group["notRequested" if row["notRequested"] else row["state"]] += 1
    return counts


def download(db, key, position):
    manifest = dict(verified_files(db, key, PROVIDER, only={"documents.jsonl"}))
    lines = manifest.get("documents.jsonl", b"").splitlines()
    require(1 <= position <= len(lines), "Unknown document")
    item = json.loads(lines[position - 1])
    require(item.get("state") == "saved", "Document unavailable")
    path = path_for(item)
    body = dict(verified_files(db, key, PROVIDER, only={path})).get(path)
    require(
        body is not None
        and len(body) == item.get("size")
        and hashlib.sha256(body).hexdigest() == item["sha256"],
        "Document size mismatch",
    )
    return body, headers_for(item.get("name") or "Attachment.bin")


def headers_for(name):
    name = str(name)
    name = (
        re.sub(r'[\\/\x00-\x1f\x7f:"<>|?*\u202a-\u202e\u2066-\u2069]', "_", name).strip(
            " ."
        )[:180]
        or "Attachment.bin"
    )
    return {
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "sandbox",
    }
