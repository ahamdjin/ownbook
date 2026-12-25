"""Run with benchmarks/isolated_tryton.py -m unittest tryton_engine.test_commit."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import operations
import tryton_engine as engine


@unittest.skipUnless(engine.enabled(), "requires dedicated Tryton PostgreSQL")
class CommitRecovery(unittest.TestCase):
    def test_parallel_import_previews(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        invoke = engine.invoke
        started = Barrier(2)

        def synchronize(action, **kw):
            if action == "preview":
                started.wait(timeout=30)
            return invoke(action, **kw)

        def preview(name):
            key = operations.initialize(folder, name, sample=True, preview=True)
            return operations.snapshot(folder / (key + ".sqlite"))

        with patch.object(engine, "invoke", side_effect=synchronize):
            with ThreadPoolExecutor(max_workers=2) as pool:
                left, right = pool.map(preview, ("Left", "Right"))
        self.assertEqual(started.n_waiting, 0)
        self.assertEqual(left["company"]["name"], "Left")
        self.assertEqual(right["company"]["name"], "Right")
        self.assertTrue(left["acts"])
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
