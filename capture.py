"""Verify the complete content-addressed inventory before using any artifact."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from migration import require

APPLICATION = "OwnBook"
DESKTOP_IIF = "ownbook/desktop-iif"
PREVIOUS_IIF = "ledgerarchive/desktop-iif"
# The historical identifier is part of the digest. Never rewrite stored identities.
LEGACY_IIF = "flexigotech/desktop-iif"
IIF_LABEL = f"{APPLICATION} · QuickBooks Desktop IIF"


def identity(repo, revision, files):
    # Keep the original pathlib ordering, including for nested Desktop snapshots.
    files = sorted(files, key=lambda row: Path(row[0]))
    return hashlib.sha256(json.dumps([repo, revision, files]).encode()).hexdigest()


def verified_files(db, key, expected_repo=None, *, only=None):
    """Always check the entire inventory, then hash each requested payload before use."""
    row = db.execute("SELECT repo,revision FROM captures WHERE id=?", (key,)).fetchone()
    require(row, "Unknown capture")
    repo, rev = row
    require(expected_repo is None or repo == expected_repo, "Wrong capture provider")
    inventory = db.execute(
        "SELECT file,sha256,records FROM artifacts WHERE capture=?", (key,)
    ).fetchall()
    require(
        inventory and identity(repo, rev, inventory) == key,
        "Incomplete or altered capture inventory",
    )
    for name, sha, count in inventory:
        path = Path(name)
        require(
            name
            and not path.is_absolute()
            and ".." not in path.parts
            and path.as_posix() == name
            and "\\" not in name
            and ":" not in name,
            "Invalid archived path",
        )
        if only is not None and name not in only:
            continue
        row = db.execute(
            "SELECT payload FROM artifacts WHERE capture=? AND file=?", (key, name)
        ).fetchone()
        require(
            row and hashlib.sha256(row[0]).hexdigest() == sha,
            "Damaged artifact " + name,
        )
        yield name, row[0]


def restore(db, key, target):
    target = Path(target)
    if os.path.lexists(target):
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=target.parent) as temp:
        staged = Path(temp) / "files"
        staged.mkdir(mode=0o700)
        for name, payload in verified_files(db, key):
            path = staged / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(payload)
        if os.path.lexists(target):
            raise FileExistsError(target)
        staged.rename(target)
