"""Create a matched local accounting backup without copying credentials or CRM data."""

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from uuid import uuid4

import operations
from migration import require
from tryton_engine import ROOT, STORE, audit, exists, state


def backup(key):
    require(re.fullmatch("[a-f0-9]{32}", key), "Invalid workspace ID")
    path = ROOT / "data/workspaces" / (key + ".sqlite")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = STORE / "backups" / key / (stamp + "-" + uuid4().hex[:8])
    folder.mkdir(parents=True, mode=0o700)
    # The workspace lock blocks app mutations while both snapshots are taken.
    with operations.transaction(path, False) as (conn, _session):
        require(
            exists(conn) and state(conn)["key"] == key,
            "Expected bound Tryton workspace",
        )
        proof = audit(conn)
        require(proof, "Cannot back up a migration preview")
        target = folder / path.name
        with closing(sqlite3.connect(target)) as db:
            conn.connection.driver_connection.backup(db)
            require(
                db.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                "Invalid local copy",
            )
            require(
                db.execute("SELECT tid FROM tryton_book").fetchone()
                == (state(conn)["tid"],),
                "Mismatched local copy",
            )
        docker = [
            "docker",
            "--context",
            "colima-ledgerarchive",
            "exec",
            "-i",
            "ledgerarchive-accounting-pg",
        ]
        dump = folder / "accounting.dump"
        with dump.open("xb") as output:
            subprocess.run(
                [*docker, "pg_dump", "-U", "tryton", "-Fc", "-d", "la_" + key],
                stdout=output,
                check=True,
            )
        with dump.open("rb") as source:
            inventory = subprocess.check_output(
                [*docker, "pg_restore", "--list"], stdin=source
            )
            for table in (
                b"account_move",
                b"account_move_line",
                b"la_book",
                b"la_move",
            ):
                require(
                    b"TABLE DATA public " + table + b" " in inventory,
                    "Missing accounting table",
                )
        hashes = {}
        for item in [target, dump]:
            with item.open("rb") as stream:
                hashes[item.name] = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest = dict(book=key, tid=state(conn)["tid"], sha256=hashes, proof=proof)
        with (folder / "manifest.json").open("x") as out:
            json.dump(manifest, out, indent=2)
    return folder


if __name__ == "__main__":
    os.umask(0o077)
    print(backup(sys.argv[1]))
