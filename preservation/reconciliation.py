"""Report decoded rows, corrections and source-only values, and copy eligible attachments."""

import json
from collections import defaultdict
from pathlib import PurePosixPath

from migration import require

from .report_fields import row_id


def row_info(review, idx, table, i):
    if i == table["header"]:
        return dict(status="Heading")
    if "duplicateOf" in table:
        return dict(status="Overlap", duplicateOf=table["duplicateOf"])
    if review.get("blocked"):
        return dict(status="Pending review")
    decision = review.get("outcomes", {}).get(str(idx), {}).get(str(i))
    if decision:
        return decision
    return dict(status="Source only")


def ledger(db, key, repo):
    """Read each verified upload once. Return a stream independent of the connection."""
    from capture import verified_files
    from saved_uploads import metadata

    from .report_fields import indexed_tables

    meta = metadata(db, key, repo)
    review = meta.get("fileReview", {})
    require(review.get("reconciliation"), "Choose a parsed manual import.")
    originals = review["originals"]
    paths = ["files/" + f["sha256"] + ".bin" for f in originals]
    files = dict(verified_files(db, key, repo, only=set(paths)))
    uploads = [(f["name"], files[path]) for f, path in zip(originals, paths)]

    def stream():
        yield (
            json.dumps(
                dict(capture=key, provider=repo, review=review), ensure_ascii=False
            )[:-1]
            + ',"sourceRows":['
        )
        first = True
        for idx, (name, rows, origin) in enumerate(
            indexed_tables(uploads, True, preserve_text=True, strict=meta.get("evidenceVersion"), meta=meta)
        ):
            report = review["reports"][idx]
            table = report.get("table")
            if not table:
                continue
            require(
                name == report["file"]
                and table["digest"] == origin["digest"]
                and table["sheet"] == origin["sheet"]
                and len(rows) == table["rows"],
                "Source mismatch.",
            )
            parsed = set(table.get("parsedRows", []))
            for i, row in enumerate(rows):
                result = dict(
                    report=idx,
                    row=i + 1,
                    id=row_id(meta, table, i),
                    values=row,
                    **row_info(review, idx, table, i),
                )
                if i in parsed and result["status"] == "Source only":
                    result["status"] = "Parsed for " + report["kind"]
                yield ("" if first else ",") + json.dumps(result, ensure_ascii=False)
                first = False
        yield "]}"

    return stream()


def copy_attachments(db, controls, conn, originals, mapped):
    """Keep linked originals, allowing inline display only for supported signatures."""
    import io
    import zipfile
    from hashlib import sha256

    import invoicing
    from capture import verified_files
    from import_review import provider

    key = (controls.get("qbo") or controls.get("xero") or {}).get("capture")
    if not key:
        return
    refs = defaultdict(list)
    for kind, records in originals.items():
        if kind.startswith("_") or not isinstance(records, dict):
            continue
        for uid, obj in records.items():
            for ref in obj.get("SourceAttachments", []):
                refs["files/" + ref["source"] + ".bin"].append((kind, uid, ref))
    if not refs:
        return
    invoicing.install(conn)
    for path, blob in verified_files(db, key, provider(db, key), only=set(refs)):
        for kind, uid, ref in refs[path]:
            name = ref["file"]
            current = "upload" in ref
            raw = blob
            # DOCX is itself a ZIP. Use the same container decision as the report reader.
            zipped = PurePosixPath(ref["upload"]).suffix.lower() == ".zip" if current else blob.startswith(b"PK")
            if zipped:
                from .reader import MAX_EXPANDED, MAX_ZIP_DEPTH

                chain = ref.get("archivePath", [name])
                require(0 < len(chain) <= MAX_ZIP_DEPTH and "/".join(chain) == name,
                        "Invalid attachment location.")
                remaining = MAX_EXPANDED
                for member in chain:
                    with zipfile.ZipFile(io.BytesIO(raw)) as z:
                        remaining -= z.getinfo(member).file_size
                        require(remaining >= 0, "Oversized attachment.")
                        raw = z.read(member)
            mime = invoicing.source_mime(raw, download=current)
            if not mime:
                continue
            digest = sha256(raw).hexdigest()
            conn.exec_driver_sql(
                "INSERT OR IGNORE INTO invoice_files VALUES(?,?,?)", (digest, mime, raw)
            )
            mapped[kind, uid].append(
                dict(
                    id=digest,
                    mime=mime,
                    name=PurePosixPath(name).name,
                    size=len(raw),
                    rendered=False,
                    **({"source": ref["source"], "sheet": ref["sheet"]} if current else {}),
                )
            )


def verify_attachments(conn, acts):
    """A reference alone cannot prove the linked file survived the restore."""
    from hashlib import sha256
    import invoicing

    checked = {}
    for act in acts:
        for item in act["detail"].get("sourceFiles", []):
            if "source" not in item:
                continue
            digest = item["id"]
            if digest not in checked:
                row = conn.exec_driver_sql("SELECT mime,content FROM invoice_files WHERE id=?", (digest,)).first()
                require(row and sha256(row[1]).hexdigest() == digest
                        and invoicing.source_mime(row[1], download=True) == row[0],
                        "Missing or damaged imported attachment.")
                checked[digest] = (row[0], len(row[1]))
            require(checked[digest] == (item["mime"], item["size"]),
                    "Imported attachment metadata differs.")
