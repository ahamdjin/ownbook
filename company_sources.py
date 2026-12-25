"""Local company identity across verified imports. Never match by display name."""

import hashlib
import json
import re
from migration import require


def tenant_id(value):
    """Only UUIDs have case-insensitive spelling. Preserve user-assigned IDs."""
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value, re.I):
        return value.lower()
    return value


def identity(db, controls):
    if "qbo" in controls:
        source = controls["qbo"]
        parts = ("qbo", source.get("environment"), source.get("realm"))
    elif "xero" in controls:
        row = db.execute(
            "SELECT payload FROM artifacts WHERE capture=? AND file='tenant.json'",
            (controls["xero"]["capture"],),
        ).fetchone()
        if not row:
            return None
        parts = ("xero", tenant_id(json.loads(row[0]).get("tenantId")))
    else:
        return None
    if not all(parts):
        return None
    return hashlib.sha256(json.dumps(list(map(str, parts))).encode()).hexdigest()


def bind(book_db, archive_db, controls):
    # A book must remember its company even if its original backup is offline.
    code = identity(archive_db, controls)
    if code:
        book_db.execute("CREATE TABLE import_binding (company_key TEXT PRIMARY KEY)")
        book_db.execute("INSERT INTO import_binding VALUES (?)", (code,))


def read(db):
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='import_binding'"
    ).fetchone():
        return db.execute("SELECT company_key FROM import_binding").fetchone()[0]
    return None


class WorkspaceIndex:
    """Index new bindings and resolve older books by their original snapshot."""

    def __init__(self, books, candidates):
        self.books = books
        self.by_snapshot = {
            snapshot: controls.get("_company_key")
            for _, snapshot, _, controls in candidates.values()
        }

    def matches(self, snapshot):
        if not snapshot:
            return []
        code = self.by_snapshot.get(snapshot)
        matches = []
        for item in self.books:
            original = item.get("_snapshot")
            same = original == snapshot
            other = (item.get("_binding"), self.by_snapshot.get(original))
            if same or (code and code in other):
                matches.append(dict(id=item["id"], name=item["name"], exact=same))
        return sorted(
            matches, key=lambda item: (not item["exact"], item["name"].casefold())
        )

    def check(self, snapshot, copy_of):
        matches = self.matches(snapshot)
        if copy_of is not None:
            require(
                any(r["id"] == copy_of for r in matches),
                "The selected company has changed. Reopen Import data and check the workspace.",
            )
        else:
            require(
                not matches,
                "This company already has a workspace. Open it or confirm a separate copy.",
            )
