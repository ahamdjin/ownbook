"""Offline Mac checkpoint invariants. No containers or installed app required."""

import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import archive
import capture
from macos import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_reject_mixed_stores_before_writing(self):
        path = self.root / "snapshot/docker/ledger.tar"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"one")
        manifest = self.root / "manifest.json"
        manifest.write_text(
            json.dumps({"format": 1, "files": recovery.inventory(self.root / "snapshot")})
        )
        checksum = recovery.digest(manifest)
        with patch.object(recovery.Installation, "d") as engine:
            instance = recovery.Installation.__new__(recovery.Installation)
            path.write_bytes(b"two")
            with self.assertRaisesRegex(ValueError, "mismatched"):
                instance.restore(self.root, checksum)
            path.rename(self.root / "held")
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                instance.restore(self.root, checksum)
            with self.assertRaisesRegex(ValueError, "Wrong checkpoint"):
                instance.restore(self.root, "bad")
            engine.assert_not_called()

    def test_matching_tid_alone_does_not_validate_commercial_data(self):
        key = "b" * 32
        folder = self.root / "tryton/backups" / key / "test"
        folder.mkdir(parents=True)
        path = folder / (key + ".sqlite")
        with closing(sqlite3.connect(path)) as db:
            db.executescript("create table tryton_moves(txn);create table custom(value);")
        dump = folder / "accounting.dump"
        dump.write_bytes(b"dump")
        checks = {f.name: recovery.digest(f) for f in (path, dump)}
        (folder / "manifest.json").write_text(
            json.dumps({"book": key, "tid": "first", "sha256": checks, "proof": {"postedMoves": 0}})
        )
        with closing(sqlite3.connect(":memory:")) as live:
            with closing(sqlite3.connect(path)) as db:
                db.backup(live)
            recovery.paired_backup(self.root, key, "first", live)
            with self.assertRaisesRegex(ValueError, "current book"):
                recovery.paired_backup(self.root, key, "second", live)
            live.execute("insert into custom values ('000001')")
            with self.assertRaisesRegex(ValueError, "differs"):
                recovery.paired_backup(self.root, key, "first", live)
            dump.write_bytes(b"damaged")
            with self.assertRaisesRegex(ValueError, "Damaged"):
                recovery.paired_backup(self.root, key, "first", live)

    def test_verify_original_artifacts_for_both_providers(self):
        for provider in ("xero", "qbo"):
            with self.subTest(provider=provider):
                path = self.root / (provider + ".sqlite")
                with closing(archive.connect(path)) as db:
                    db.executescript("""
                        create table captures(id,repo,revision);
                        create table artifacts(capture,file,sha256,records,payload);
                    """)
                    payload = b"original"
                    row = ("proof.csv", hashlib.sha256(payload).hexdigest(), 1)
                    cap = capture.identity(provider, "1", [row])
                    controls = json.dumps({provider: {"capture": cap}}).encode()
                    key = archive.digest(provider, b"journal", controls)
                    db.execute(
                        "insert into sources values(?,?,?,?,NULL)",
                        (key, provider, b"journal", controls),
                    )
                    db.execute("insert into captures values(?,?,?)", (cap, provider, "1"))
                    db.execute("insert into artifacts values(?,?,?,?,?)", (cap, *row, payload))
                    db.commit()
                    recovery.verify_archive(path, {key})
                    db.execute("update artifacts set payload=?", (b"bad",))
                    db.commit()
                    with self.assertRaisesRegex(ValueError, "Damaged artifact"):
                        recovery.verify_archive(path, {key})
                    db.execute("delete from artifacts")
                    db.commit()
                    with self.assertRaisesRegex(ValueError, "Incomplete"):
                        recovery.verify_archive(path, {key})
