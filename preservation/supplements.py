"""Keep user-supplied QuickBooks exports alongside an immutable source capture."""
import base64
import hashlib
import json
from pathlib import Path
import re
import tempfile

from capture import identity, restore, verified_files
from migration import require
from qbo_migration import PROVIDER

INDEX = "supplements/index.json"
EXTENSIONS = ("pdf", "csv", "xlsx", "xls", "txt", "json", "jpg", "jpeg", "png")
from .limits import BATCH_BYTES, BATCH_FILES, LIMIT_MESSAGE
OTHER = "Other"


def allowed(path):
    return path == INDEX or bool(re.fullmatch(
        r"supplements/[0-9a-f]{64}\.(" + "|".join(EXTENSIONS) + ")", path
    ))


def extension(name):
    require(isinstance(name, str) and 1 <= len(name) <= 240
            and not re.search(r'[\\/\x00-\x1f\x7f:"<>|?*\u202a-\u202e\u2066-\u2069]', name),
            "Use a simple file name without folders or special characters.")
    ext = Path(name).suffix[1:].lower()
    require(ext in EXTENSIONS, "Choose a PDF, spreadsheet, CSV, text, JSON, JPEG or PNG file.")
    return ext


def validate(raw, inventory, revision):
    """Derive the base ID from the bytes in THIS package, never a trusted parent pointer."""
    base = [r for r in inventory if not r[0].startswith("supplements/")]
    extra = {p: sha for p, sha, _ in inventory if p.startswith("supplements/") and p != INDEX}
    if raw is None:
        require(not extra, "Missing additional file index")
        return None
    doc = json.loads(raw)
    require(isinstance(doc, dict) and doc.get("version") == 1 and
            doc.get("sourceCapture") == identity(PROVIDER, revision, base),
            "Additional files are associated with a different QuickBooks backup")
    items = doc.get("files")
    require(isinstance(items, list) and items, "Invalid additional file list")
    seen = set()
    for item in items:
        require(isinstance(item, dict), "Invalid additional file")
        ext = extension(item.get("name"))
        sha = item.get("sha256")
        path = f"supplements/{sha}.{ext}"
        category = item.get("category")
        require(isinstance(sha, str) and allowed(path) and extra.get(path) == sha
                and item.get("path") == path and type(item.get("bytes")) is int
                and 0 < item["bytes"] <= BATCH_BYTES
                and isinstance(category, str) and re.fullmatch("[A-Za-z0-9_]{1,96}", category)
                and (category, sha) not in seen, "Invalid additional file reference")
        seen.add((category, sha))
    require(set(extra) == {r["path"] for r in items}, "Unlisted additional files")
    return doc


def read(db, key):
    revision = db.execute("SELECT revision FROM captures WHERE id=?", (key,)).fetchone()[0]
    rows = db.execute(
        "SELECT file,sha256,records FROM artifacts WHERE capture=?", (key,)
    ).fetchall()
    paths = {r[0] for r in rows if r[0].startswith("supplements/")}
    if not paths:
        return None
    sizes = {}
    index = None
    for path, data in verified_files(db, key, PROVIDER, only=paths):
        if path == INDEX:
            index = data
        sizes[path] = len(data)
    result = validate(index, rows, revision)
    require(all(sizes[r["path"]] == r["bytes"] for r in result["files"]),
            "Additional file size mismatch")
    return result


def add(db, key, payload):
    from connectors import store
    from qbo_backup import PROFILE
    from qbo_recovery import writer

    batch = payload.get("files")
    require(payload.get("capture") == key, "The selected backup changed. Select it again.")
    require(isinstance(batch, list) and 0 < len(batch) <= BATCH_FILES,
            f"Choose 1 to {BATCH_FILES} files per batch.")
    with writer(db), tempfile.TemporaryDirectory() as tmp:
        original = dict(verified_files(db, key, PROVIDER, only={"source.json"}))
        meta = json.loads(original.get("source.json", b"{}"))
        require(meta.get("profile") == PROFILE, "Choose a full QuickBooks backup.")
        revision = db.execute("SELECT revision FROM captures WHERE id=?", (key,)).fetchone()[0]
        doc = read(db, key) or dict(version=1, sourceCapture=key, files=[])
        present = {(r["category"], r["sha256"]) for r in doc["files"]}
        stage = Path(tmp) / "company"
        restore(db, key, stage)
        (stage / "supplements").mkdir(exist_ok=True)
        count = total = 0
        for entry in batch:
            require(isinstance(entry, dict), "Invalid file selection")
            name, category = entry.get("name"), entry.get("category")
            ext = extension(name)
            require(isinstance(category, str) and re.fullmatch("[A-Za-z0-9_]{1,96}", category)
                    and (category == OTHER or category in meta.get("datasets", {})),
                    "Choose a category from this QuickBooks backup.")
            encoded = entry.get("data")
            require(isinstance(encoded, str) and encoded, "Empty file. Select a different export.")
            try:
                data = base64.b64decode(encoded, validate=True)
            except ValueError:
                raise ValueError("Could not read the export. Select it again.") from None
            total += len(data)
            require(data and total <= BATCH_BYTES, LIMIT_MESSAGE)
            sha = hashlib.sha256(data).hexdigest()
            if (category, sha) in present:
                continue
            present.add((category, sha))
            path = f"supplements/{sha}.{ext}"
            if not (stage / path).exists():
                (stage / path).write_bytes(data)
            doc["files"].append(dict(name=name, category=category, bytes=len(data),
                                     path=path, sha256=sha))
            count += 1
        if not count:
            return key, 0
        doc["files"].sort(key=lambda r: (r["category"], r["sha256"]))
        (stage / INDEX).write_text(json.dumps(doc, sort_keys=True))
        return store(db, PROVIDER, stage, revision=revision), count


def download(db, key, position):
    from source_documents import headers_for

    doc = read(db, key)
    require(doc and 1 <= position <= len(doc["files"]), "Unknown additional file")
    item = doc["files"][position - 1]
    path = item["path"]
    body = dict(verified_files(db, key, PROVIDER, only={path}))[path]
    return body, headers_for(item["name"])
