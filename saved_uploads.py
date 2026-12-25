"""Use an earlier manual upload with a matching connected backup, without re-uploading."""

import base64
import json
import re
from hashlib import sha256

from capture import verified_files
from connectors import QBO, XERO
from migration import require
from preservation.limits import BATCH_BYTES, BATCH_FILES

METADATA = {QBO: "source.json", XERO: "tenant.json"}


def scope(repo, meta, *, manual):
    if meta.get("incompleteRecords") or meta.get("fileReview", {}).get("storageOnly"):
        return None
    if repo == QBO:
        if meta.get("profile") != ("qbo-files-v1" if manual else "qbo-backup-v2"):
            return None
        fields = ("realm", "environment", "company", "from", "through")
    else:
        if manual:
            if meta.get("profile") != "xero-files-v1":
                return None
        elif meta.get("profile") not in (None, "xerotrust"):
            return None
        from company_sources import tenant_id
        meta = dict(meta, tenantId=tenant_id(meta.get("tenantId")))
        fields = ("tenantId", "tenantName")
    key = tuple(meta.get(k) for k in fields)
    return key if all(isinstance(v, str) and v for v in key) else None


def metadata(db, key, repo):
    require(
        isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key),
        "Select a saved import.",
    )
    path = METADATA[repo]
    files = dict(verified_files(db, key, repo, only={path}))
    require(path in files, "Missing company details.")
    return json.loads(files[path])


def available(db, target, repo):
    """List local candidates for the picker. The save operation rechecks both captures."""
    if repo not in METADATA:
        return []
    base = db.execute(
        "SELECT payload FROM artifacts WHERE capture=? AND file=?",
        (target, METADATA[repo]),
    ).fetchone()
    if not base:
        return []
    base = json.loads(base[0])
    match = scope(repo, base, manual=False)
    if not match:
        return []
    present = {f["sha256"] for f in base.get("fileReview", {}).get("originals", [])}
    choices = []
    for key, date, raw, digest in db.execute(
        """SELECT c.id, c.captured, a.payload, a.sha256 FROM captures c
        JOIN artifacts a ON a.capture=c.id AND a.file=?
        WHERE c.repo=? AND c.revision=? ORDER BY c.captured DESC, c.rowid DESC""",
        (METADATA[repo], repo, "qbo-files-v1" if repo == QBO else "xero-files-v1"),
    ):
        if sha256(raw).hexdigest() != digest:
            continue
        info = json.loads(raw)
        if scope(repo, info, manual=True) != match:
            continue
        files = info.get("fileReview", {}).get("originals", [])
        if any(f["sha256"] not in present for f in files):
            choices.append(
                {"id": key, "date": date, "files": [f["name"] for f in files]}
            )
    return choices


def resolve(db, payload, repo):
    """Feed only verified original bytes back through the normal upload pipeline."""
    if "savedUpload" not in payload:
        return payload
    require(
        payload.get("confirmed") is True
        and not payload.get("files")
        and not payload.get("replaceOriginal"),
        "Choose one saved upload and confirm its period.",
    )
    source = payload["savedUpload"]
    target = payload.get("capture")
    require(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='captures'"
        ).fetchone(),
        "No saved imports.",
    )
    base = metadata(db, target, repo)
    info = metadata(db, source, repo)
    match = scope(repo, base, manual=False)
    require(
        match and scope(repo, info, manual=True) == match,
        "Choose a file import with matching company details and reporting period.",
    )
    items = info.get("fileReview", {}).get("originals", [])
    require(
        0 < len(items) <= BATCH_FILES and sum(r["bytes"] for r in items) <= BATCH_BYTES,
        "Invalid saved file inventory.",
    )
    selected = {"files/" + r["sha256"] + ".bin": r for r in items}
    require(len(selected) == len(items), "Repeated original in saved files.")
    batch = []
    for path, raw in verified_files(db, source, repo, only=selected):
        row = selected[path]
        require(
            len(raw) == row["bytes"] and sha256(raw).hexdigest() == row["sha256"],
            "Saved original differs from its receipt.",
        )
        batch.append(
            {"name": row["name"], "data": base64.b64encode(raw).decode("ascii")}
        )
    require(len(batch) == len(items), "Missing saved originals.")
    return {**payload, "files": batch}
