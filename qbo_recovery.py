"""Durable, local-only checkpoints for a single QuickBooks capture.

A checkpoint is never a ledger input. Recovery seals the bytes as a new
content-addressed archive, with incomplete accounting reads quarantined.
"""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import uuid

import connectors as c
from migration import require
from portable import allowed


@contextmanager
def writer(db):
    # Separate from SQLite's own locks. Readers can still export earlier backups.
    import fcntl

    path = db.execute("PRAGMA database_list").fetchone()[2]
    if not path:
        yield
        return
    fd = os.open(path + ".qbo.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A QuickBooks backup is already running") from None
        yield
    finally:
        os.close(fd)


def installed(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='qbo_progress'"
    ).fetchone()


def pending(db):
    if not installed(db):
        return []
    return [
        dict(
            id=key,
            started=started,
            period=[start, end],
            recordsFinished=bool(ready),
            responses=responses,
            savedFiles=saved,
        )
        for key, started, start, end, ready, responses, saved in db.execute(
            """SELECT id,started,start_day,end_day,ready,responses,saved FROM qbo_progress
           WHERE responses>0 ORDER BY started DESC"""
        )
    ]


def retry_allowed(db, key, realm):
    return bool(
        realm
        and installed(db)
        and db.execute(
            "SELECT 1 FROM qbo_local_downloads WHERE capture=? AND realm=? AND environment='sandbox'",
            (key, realm),
        ).fetchone()
    )


def remember(db, key, meta):
    # A restored ZIP is never allowed to supply URLs or record IDs for live reads.
    if not meta.get("incompleteRecords") and meta["environment"] == "sandbox":
        db.execute(
            "INSERT OR IGNORE INTO qbo_local_downloads VALUES(?,?,?)",
            (key, meta["realm"], meta["environment"]),
        )


def digest(previous, header, data):
    return sha256(
        previous + sha256(header.encode()).digest() + sha256(data).digest()
    ).digest()


class Checkpoint:
    def __init__(self, db, meta, parent=None):
        db.executescript("""
        CREATE TABLE IF NOT EXISTS qbo_progress(
            id TEXT PRIMARY KEY, started TEXT DEFAULT CURRENT_TIMESTAMP,
            start_day TEXT,end_day TEXT,ready INTEGER DEFAULT 0,
            responses INTEGER DEFAULT 0, saved INTEGER DEFAULT 0, chain BLOB);
        CREATE TABLE IF NOT EXISTS qbo_chunks(
            run TEXT REFERENCES qbo_progress(id) ON DELETE CASCADE,
            seq INTEGER, header TEXT NOT NULL, data BLOB NOT NULL,
            PRIMARY KEY(run,seq));
        CREATE TABLE IF NOT EXISTS qbo_local_downloads(
            capture TEXT PRIMARY KEY, realm TEXT,environment TEXT);
        """)
        self.db = db
        self.key = uuid.uuid4().hex
        self.chain = bytes.fromhex(self.key)
        self.n = 0
        self.parent = parent
        self.initial = json.dumps(meta)
        self.period = (meta["from"], meta["through"])
        self.persisted = {}

    def append(self, header, data=b""):
        header = json.dumps(header)
        self.n += 1
        self.chain = digest(self.chain, header, data)
        self.db.execute(
            "INSERT INTO qbo_chunks VALUES(?,?,?,?)", (self.key, self.n, header, data)
        )

    def raw(self, kind, entry, data):
        with self.db:
            if not self.n:
                self.db.execute(
                    "INSERT INTO qbo_progress(id,start_day,end_day) VALUES(?,?,?)",
                    (self.key, *self.period),
                )
                self.append(
                    {"initial": json.loads(self.initial), "parent": self.parent}
                )
                if self.parent:
                    self.db.execute(
                        "UPDATE qbo_progress SET ready=1 WHERE id=?", (self.key,)
                    )
            self.append(dict(raw=entry, kind=kind), data)
            self.db.execute(
                "UPDATE qbo_progress SET chain=?,responses=responses+1 WHERE id=?",
                (self.chain, self.key),
            )

    def report_period(self, kind, window):
        # Raw payloads are already durable. Record the selected response separately
        # so a rejected parent and its shorter replacements cannot both be counted.
        with self.db:
            self.append(dict(reportPeriod=window,kind=kind))
            self.db.execute("UPDATE qbo_progress SET chain=? WHERE id=?", (self.chain,self.key))

    def datasets(self, cap, name):
        from qbo_migration import filename

        if not self.n:
            return
        with self.db:
            for item, details in cap.meta["datasets"].items():
                # Also retain empty/denied categories preceding the first
                # successful response, without copying every extra list again.
                marker = (details.get("count"), len(details.get("responses", [])))
                if self.persisted.get(item) != marker:
                    self.persisted[item] = marker
                    data = (cap.folder / filename(item)).read_bytes()
                    self.append(dict(entity=item, details=details), data)
            self.append(
                dict(
                    summary={
                        k: v
                        for k, v in cap.meta.items()
                        if k not in ("counts", "datasets")
                    }
                )
            )
            self.db.execute(
                "UPDATE qbo_progress SET chain=? WHERE id=?", (self.chain, self.key)
            )

    def ready(self, cap):
        if self.n:
            with self.db:
                self.append(dict(records=cap.meta))
                self.db.execute(
                    "UPDATE qbo_progress SET ready=1,chain=? WHERE id=?",
                    (self.chain, self.key),
                )

    def document(self, cap, item, position=None):
        if not self.n:
            return
        saved = item["state"] == "saved"
        data = (cap.folder / item["path"]).read_bytes() if saved else b""
        with self.db:
            self.append(dict(document=item, position=position), data)
            self.db.execute(
                "UPDATE qbo_progress SET chain=?,saved=saved+? WHERE id=?",
                (self.chain, int(saved), self.key),
            )


def seal(db, run, cap):
    # Only transient copies are released after the permanent archive commits.
    key = c.store(db, c.QBO, cap.folder)
    with db:
        remember(db, key, cap.meta)
        db.execute("DELETE FROM qbo_chunks WHERE run=?", (run,))
        db.execute("DELETE FROM qbo_progress WHERE id=?", (run,))
    return key, cap.meta


def partial_pages(cap):
    """Make complete query pages searchable when their list never finished."""
    from qbo_migration import filename

    from preservation import additional
    from preservation.pagination import Pages

    for kind, info in list(cap.meta["datasets"].items()):
        if kind in cap.meta["counts"]:
            continue
        name = filename(kind)
        require(allowed(name), "Invalid recovery category")
        count = 0
        offset = 1
        pages = Pages(cap, kind, info)
        for entry in info.get("responses", []):
            if entry.get("status", 200) != 200 or not entry["params"].get("query", "").startswith("SELECT * FROM "):
                continue
            try:
                body = json.loads(
                    (cap.folder / entry["path"]).read_bytes(), parse_float=str
                )
            except (ValueError, UnicodeError):
                continue
            page = body.get("QueryResponse") if isinstance(body, dict) else None
            if not isinstance(page, dict) or "Fault" in page:
                continue
            # A crash can leave only the raw page. Rebuild side collections
            # from this incomplete dataset, never from already committed pages.
            additional.collect(cap, kind, page, entry)
            if page.get("startPosition", offset) != offset:
                continue
            aliases = {
                "CreditCardPayment": "CreditCardPaymentTxn",
                "ReimburseCharge": "ReimburseCarge",
            }
            rows = page.get(kind, page.get(aliases.get(kind)))
            if (
                not isinstance(rows, list)
                or not rows
            ):
                continue
            with (cap.folder / name).open("a", encoding="utf-8") as out:
                for row in pages.collect(rows, offset, entry["path"]):
                    out.write(json.dumps(row) + "\n")
                    count += 1
            offset += len(rows)
        if count:
            info["count"] = cap.meta["counts"][kind] = count
            info["state"] = "partial"


def recover(db, run):
    from qbo_backup import Capture
    from qbo_migration import filename
    from source_documents import path_for

    with writer(db), tempfile.TemporaryDirectory() as folder:
        row = (
            db.execute("SELECT chain FROM qbo_progress WHERE id=?", (run,)).fetchone()
            if installed(db)
            else None
        )
        require(row, "Unknown or already recovered backup")
        chain = bytes.fromhex(run)
        cap = None
        ready = False
        for header, data in db.execute(
            "SELECT header,data FROM qbo_chunks WHERE run=? ORDER BY seq", (run,)
        ):
            chain = digest(chain, header, data)
        require(chain == row[0], "Damaged recovery checkpoint")
        for header, data in db.execute(
            "SELECT header,data FROM qbo_chunks WHERE run=? ORDER BY seq", (run,)
        ):
            evt = json.loads(header)
            if "initial" in evt:
                m = evt["initial"]
                cap = Capture(
                    Path(folder),
                    m["realm"],
                    m["environment"],
                    m["from"],
                    m["through"],
                    None,
                )
                cap.meta = m
                if evt.get("parent"):
                    restore_base(db, cap, evt["parent"])
                    ready = True
                continue
            require(cap is not None, "Missing recovery header")
            if "raw" in evt:
                entry = evt["raw"]
                path = entry["path"]
                require(
                    allowed(path) and path.startswith("raw/"),
                    "Invalid recovery response",
                )
                (cap.folder / path).write_bytes(data)
                item = cap.meta["datasets"].setdefault(
                    evt["kind"],
                    dict(
                        state="partial",
                        responses=[],
                        errors=[
                            dict(
                                reason="Interrupted before this category finished. See raw responses in the ZIP."
                            )
                        ],
                    ),
                )
                item["responses"].append(entry)
            elif "reportPeriod" in evt:
                item=cap.meta["datasets"][evt["kind"]]
                item.setdefault("windows", []).append(evt["reportPeriod"])
            elif "entity" in evt:
                kind = evt["entity"]
                path = filename(kind)
                require(allowed(path), "Invalid recovery category")
                (cap.folder / path).write_bytes(data)
                cap.meta["datasets"][kind] = evt["details"]
                cap.meta["counts"][kind] = evt["details"]["count"]
            elif "summary" in evt:
                cap.meta.update(evt["summary"])
            elif "records" in evt:
                ready = True
                cap.meta = evt["records"]
            elif "document" in evt:
                item = evt["document"]
                if item["state"] == "saved":
                    require(
                        len(data) == item["size"]
                        and sha256(data).hexdigest() == item["sha256"],
                        "Damaged recovery document",
                    )
                    (cap.folder / path_for(item)).write_bytes(data)
                pos = evt.get("position")
                if pos is None or pos == len(cap.files):
                    cap.files.append(item)
                else:
                    cap.files[pos] = item
        require(cap is not None, "Empty recovery checkpoint")
        from preservation import by_id, changes, links, projects, reports
        from qbo_backup import ENTITIES_ALL

        changes.interrupted(cap, ENTITIES_ALL)
        links.interrupted(cap)
        by_id.interrupted(cap)
        projects.interrupted(cap)
        if not ready:
            reports.interrupted(cap)
            partial_pages(cap)
        cap.meta["incompleteRecords"] = not ready
        cap.meta["limitations"] = [
            (
                "Recovered after the file download phase was interrupted. Check for missing files."
                if ready
                else "Interrupted during record capture. Keep this archive for recovery and start a new backup before importing."
            ),
            *cap.meta["limitations"],
        ]
        cap.finish()
        return seal(db, run, cap)


def restore_base(db, cap, key):
    """Use only the local immutable source. Never follow URLs from a restored ZIP."""
    from capture import verified_files

    require(
        retry_allowed(db, key, cap.meta["realm"]),
        "Only local backups from this sandbox can retry files",
    )
    for name, data in verified_files(db, key, c.QBO):
        require(allowed(name), "Unexpected recovery path")
        if name == "documents.jsonl":
            cap.files = list(map(json.loads, data.splitlines()))
        elif name != "source.json":
            (cap.folder / name).write_bytes(data)
            if name.startswith("raw/"):
                cap.serial = max(cap.serial, int(name[4:].split("-", 1)[0]))


def confirm_version(cap, kind, obj):
    uid = obj.get("Id")
    require(
        isinstance(uid, str) and uid.isascii() and uid.isdigit(), "Invalid source ID"
    )

    def version(r):
        return r.get("SyncToken"), (r.get("MetaData") or {}).get("LastUpdatedTime")

    token, stamp = version(obj)
    require(
        (isinstance(token, str) and token.isdigit())
        or (isinstance(stamp, str) and stamp),
        "No source version. Start a new backup to retrieve the latest files.",
    )
    row = cap.fetch(kind, kind.lower() + "/" + uid).get(kind)
    require(
        isinstance(row, dict) and row.get("Id") == uid,
        "Cannot confirm the original record",
    )
    require(
        version(row) == (token, stamp) and not row.get("sparse"),
        "Source record changed or is incomplete. Start a new backup.",
    )
    return row


def retry_document(cap, kind, obj):
    from qbo_backup import reason
    import requests

    uid = obj.get("Id")
    try:
        current = confirm_version(cap, kind, obj)
    except (
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        requests.RequestException,
    ) as error:
        return dict(
            entity=kind,
            id=uid,
            name=obj.get("FileName") or f"{kind}-{uid}.pdf",
            links=obj.get("AttachableRef"),
            state="unavailable",
            notRequested=True,
            reason=reason(error),
        )
    n = len(cap.files)
    cap.binary(kind, current, validate=lambda: confirm_version(cap, kind, obj))
    require(len(cap.files) == n + 1, "Attachment became a note. Start a new backup.")
    return cap.files.pop()


def retry_files(db, key, realm, token):
    import qbo_backup as b
    from capture import verified_files
    from preservation import links
    from datetime import datetime, timezone

    c.check(c.QBO)
    with writer(db), tempfile.TemporaryDirectory() as folder:
        require(
            retry_allowed(db, key, realm),
            "Only local backups from this sandbox can retry files",
        )
        meta = json.loads(
            dict(verified_files(db, key, c.QBO, only={"source.json"}))["source.json"]
        )
        require(
            meta.get("realm") == realm
            and meta.get("environment") == "sandbox"
            and not meta.get("incompleteRecords")
            and meta.get("profile") == b.PROFILE,
            "Source does not match the sandbox",
        )
        cap = b.Capture(
            Path(folder),
            realm,
            "sandbox",
            meta["from"],
            meta["through"],
            b.connection(realm, "sandbox", token),
        )
        cap.meta = meta
        restore_base(db, cap, key)
        indexes = {(d["entity"], d["id"]): i for i, d in enumerate(cap.files)}
        require(
            len(indexes) == len(cap.files),
            "Ambiguous file references. Start a new backup.",
        )
        cap.meta["fileRecovery"] = {
            "parent": key,
            "started": datetime.now(timezone.utc).isoformat(),
        }
        cap.checkpoint = Checkpoint(db, cap.meta, parent=key)
        attempts = 0
        for kind, obj in links.documents(cap.folder, ("Attachable", *b.PDF_TYPES)):
            if (
                kind == "Attachable"
                and obj.get("Note")
                and not b.has_file(obj)
                and not obj.get("sparse")
            ):
                continue
            pair = kind, obj.get("Id")
            position = indexes.get(pair, len(cap.files))
            if (
                position < len(cap.files)
                and cap.files[position]["state"] == "saved"
            ):
                continue
            if cap.get.throttled or cap.get.auth_failed:
                break
            item = retry_document(cap, kind, obj)
            attempts += 1
            if position == len(cap.files):
                indexes[pair] = position
                cap.files.append(item)
            else:
                cap.files[position] = item
            cap.checkpoint.document(cap, item, position)
        require(attempts, "No missing downloads to retry")
        cap.finish()
        return seal(db, cap.checkpoint.key, cap)
