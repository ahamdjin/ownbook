"""Run with benchmarks/isolated_tryton.py -m unittest tryton_engine.test_commit."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import sqlite3
import unittest
from unittest.mock import patch

from tests.sample_book import initialize_sample
import operations
import tryton_engine as engine
from tryton_engine.backup import backup


@unittest.skipUnless(engine.enabled(), "requires dedicated Tryton PostgreSQL")
class CommitRecovery(unittest.TestCase):
    @unittest.skipUnless(engine.TEST is not None, "requires disposable cluster")
    def test_matched_backup_uses_selected_cluster(self):
        folder = engine.STORE / "workspaces"
        folder.mkdir(exist_ok=True)
        key = initialize_sample(folder, "Backup isolation")
        path = folder / (key + ".sqlite")
        proof = operations.check(path)["tryton"]
        target = backup(key)
        self.assertEqual(target.parent, engine.STORE / "backups" / key)
        manifest = json.loads((target / "manifest.json").read_text())
        self.assertEqual(manifest["book"], key)
        self.assertEqual(manifest["proof"], proof)
        self.assertGreater(proof["postedMoves"], 0)
        self.assertEqual(set(manifest["sha256"]), {path.name, "accounting.dump"})
        for filename, expected in manifest["sha256"].items():
            with (target / filename).open("rb") as stream:
                self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), expected)
        for copy in (path, target / path.name):
            db = sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)
            self.addCleanup(db.close)
            self.assertEqual(
                db.execute("SELECT key, tid FROM tryton_book").fetchall(),
                [(key, manifest["tid"])],
            )

    def test_parallel_import_previews(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        invoke = engine.invoke
        started = Barrier(2)

        def synchronize(action, **kw):
            if action == "preview":
                started.wait(timeout=30)
            return invoke(action, **kw)

        # A preview is a single, rolled-back native transaction. Exercise
        # the import path with independent real journal reads in each thread.
        from contextlib import closing
        import archive
        from tests.test_archive import J, C
        from tests.test_book import ROLES

        def preview(name):
            with closing(archive.connect(":memory:")) as db:
                source = archive.ingest(db, "journal-v1", J, C)
                key = operations.initialize(
                    folder, name, source=(db, source, ROLES), preview=True
                )
            return operations.snapshot(folder / (key + ".sqlite"))

        with patch.object(engine, "invoke", side_effect=synchronize):
            with ThreadPoolExecutor(max_workers=2) as pool:
                left, right = pool.map(preview, ("Left", "Right"))
        self.assertEqual(started.n_waiting, 0)
        self.assertEqual(left["company"]["name"], "Left")
        self.assertEqual(right["company"]["name"], "Right")
        self.assertEqual(len(left["acts"]), 6)
        self.assertEqual(len(left["acts"]), len(right["acts"]))

    def test_interruption_on_both_sides_of_commit(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        key = operations.initialize(folder, "Commit recovery")
        path = folder / (key + ".sqlite")
        account = {a["name"]: a["id"] for a in operations.snapshot(path)["accounts"]}
        payload = dict(
            op="post",
            kind="Journal",
            request="single-save",
            version=0,
            day=date.today().isoformat(),
            lines=[
                dict(account=account["Checking"], debit="25"),
                dict(account=account["Owner equity"], credit="25"),
            ],
        )
        invoke = engine.invoke

        def interrupt(action, **kw):
            if action == "resolve":
                raise ValueError("simulated interruption")
            result = invoke(action, **kw)
            if action == "prepare" and before:
                raise ValueError("simulated interruption")
            return result

        for before in (True, False):
            with patch.object(engine, "invoke", side_effect=interrupt):
                with self.assertRaisesRegex(ValueError, "interruption"):
                    operations.mutate(path, payload)
            recovered = operations.snapshot(path)
            self.assertEqual(len(recovered["acts"]), 0 if before else 1)
            self.assertEqual(recovered["company"]["version"], 0 if before else 1)
        self.assertEqual(operations.mutate(path, payload), recovered["acts"][0]["id"])
        self.assertEqual(operations.check(path)["tryton"]["postedMoves"], 1)
        with patch.object(engine, "invoke", side_effect=ValueError("offline")):
            with self.assertRaisesRegex(ValueError, "offline"):
                operations.mutate(path, dict(payload, version=1, request="failed"))
        self.assertEqual(operations.snapshot(path), recovered)
