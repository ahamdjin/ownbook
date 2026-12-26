"""Exercise the backup, not only the response parser. No network access."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import archive
import import_review
import portable
import qbo_backup as b
import qbo_migration
import qbo_recovery
from capture import verified_files
from preservation import changes
from tests.test_qbo_backup import END, FILE, START, Source, response
from tests.test_qbo_reads import failure


class ChangingCompany(Source):
    def __init__(self):
        super().__init__()
        self.rows["Invoice"][0].update(SyncToken="4")
        self.changes = {
            "Invoice": [self.rows["Invoice"][0]],
            "Estimate": [
                dict(
                    Id="391",
                    status="Deleted",
                    MetaData=dict(LastUpdatedTime="2026-01-03T07:20:31-08:00"),
                )
            ],
        }
        self.requests = []

    def __call__(self, path, params, *args):
        if path != "cdc":
            return super().__call__(path, params, *args)
        self.requests.append(params)
        pages = []
        for name in params["entities"].split(","):
            if name in self.changes:
                items = self.changes[name]
                pages.append(
                    {name: items, "startPosition": 1, "maxResults": len(items)}
                )
        return response({"CDCResponse": [{"QueryResponse": pages or [{}]}]})


class Recent(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "db.sqlite")))
        self.src = ChangingCompany()
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.folder = self.root / "capture"
        self.folder.mkdir()

    def save(self, get=None):
        self.meta = b.Capture(
            self.folder, "123", "sandbox", START, END, get or self.src
        ).run()
        return b.c.store(self.db, b.c.QBO, self.folder)

    def roundtrip(self, key):
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        self.zip = self.enterContext(zipfile.ZipFile(stream))
        db = self.enterContext(closing(archive.connect(self.root / "copy.sqlite")))
        self.assertEqual(portable.import_zip(db, stream, key), key)
        self.assertEqual(
            dict(verified_files(self.db, key)), dict(verified_files(db, key))
        )
        self.receipt = import_review.review(db, key)["receipt"]
        self.assertEqual(
            self.receipt["recentChanges"],
            json.loads(self.zip.read("receipt.json"))["recentChanges"],
        )
        return db

    def test_notices_preserved_once_without_duplicate_posting(self):
        key = self.save()
        db = self.roundtrip(key)
        summary = self.receipt["recentChanges"]
        self.assertEqual(
            (summary["count"], summary["deleted"], summary["conflicts"]), (2, 1, [])
        )
        self.assertEqual(summary["checked"], summary["requested"])
        self.assertEqual(
            {kind for p in self.src.requests for kind in p["entities"].split(",")},
            set(b.ENTITIES_ALL) - changes.EXCLUDED,
        )
        self.assertLess(
            changes.start_time() - datetime.fromisoformat(summary["since"]),
            timedelta(days=30),
        )
        rows = import_review.review(db, key, changes.FILE, "391")
        self.assertEqual(
            json.loads(rows["rows"][0])["data"], self.src.changes["Estimate"][0]
        )
        self.assertIn(b"391", self.zip.read("Browse/Other/recent_changes-1.html"))
        self.assertEqual(
            import_review.verify_workspace(db, key, self.root)["journals"], 5
        )

    def test_three_conflicts_survive_and_stop_conversion(self):
        self.src.changes["Invoice"] = [
            dict(Id="10", SyncToken="5", CustomField=[{"StringValue": "new"}]),
            dict(Id="11", status="Deleted"),
            dict(Id="777", SyncToken="0"),
        ]
        key = self.save()
        db = self.roundtrip(key)
        conflicts = self.receipt["recentChanges"]["conflicts"]
        self.assertEqual(
            [(x["id"], x["original"]) for x in conflicts],
            [("10", 1), ("11", 2), ("777", None)],
        )
        self.assertIn(
            b"Browse/Sales/invoice-1.html#row-1", self.zip.read("Start here.html")
        )
        self.assertIn(b"Import paused", self.zip.read("Start here.html"))
        self.assertEqual(
            json.loads(
                import_review.review(db, key, "invoice.jsonl", record=1)["rows"][0]
            )["SyncToken"],
            "4",
        )
        with self.assertRaisesRegex(ValueError, "Recent QuickBooks changes conflict"):
            import_review.verify_workspace(db, key, self.root)

    def test_field_only_in_change_links_to_original_path_without_double_counting(self):
        same = {"DefinitionId": "7", "Name": "Postal", "StringValue": "00310"}
        distinct = {"DefinitionId": "9", "Name": "Confirmed", "BooleanValue": False}
        self.src.rows["Invoice"][0]["CustomField"] = [same]
        self.src.changes["Invoice"] = [
            dict(Id="10", SyncToken="5", CustomField=[same, distinct])
        ]
        key = self.save()
        db = self.roundtrip(key)
        fields = import_review.review(db, key, field_entries=True)
        self.assertEqual(len(fields), 2)
        self.assertEqual(fields[0]["file"], "invoice.jsonl")
        item = fields[1]
        self.assertEqual(item["file"], "recent_changes.jsonl")
        self.assertEqual(item["pointer"], "/data/CustomField/1")
        self.assertEqual(item["values"], {"BooleanValue": False})
        self.assertIn(
            b"Browse/Other/recent_changes-1.html#row-2",
            self.zip.read("Browse/Custom fields/index.html"),
        )

    def test_split_group_denied_type_and_oversize_read(self):
        def mixed(path, params, *args):
            if path == "cdc" and "Employee" in params["entities"].split(","):
                raise failure(400)
            return self.src(path, params, *args)

        self.src.changes["Estimate"] = [
            dict(Id=str(n + 500), status="Deleted") for n in range(1000)
        ]
        key = self.save(mixed)
        self.roundtrip(key)
        check = self.receipt["recentChanges"]
        self.assertEqual(check["deleted"], 1000)
        self.assertEqual(check["state"], "partial")
        self.assertEqual(check["checked"], check["requested"] - 2)
        self.assertEqual(self.receipt["documents"]["saved"], 5)
        meta = self.meta["datasets"][changes.NAME]
        self.assertIn("Employee", str(meta["errors"]))
        self.assertIn("Earlier changes may be missing", str(meta["errors"]))
        self.assertGreater(len({p["changedSince"] for p in self.src.requests}), 1)

    def test_inaccessible_check_does_not_lose_originals(self):
        def denied(path, params, *args):
            if path == "cdc":
                raise failure(403)
            return self.src(path, params, *args)

        key = self.save(denied)
        db = self.roundtrip(key)
        self.assertEqual(self.receipt["recentChanges"]["state"], "unavailable")
        self.assertEqual(self.receipt["documents"]["saved"], 5)
        self.assertEqual(
            import_review.verify_workspace(db, key, self.root)["journals"], 5
        )

    def test_changed_amount_without_version_is_still_a_conflict(self):
        self.src.changes["Invoice"] = [
            dict(Id="10", TotalAmt="4500.00"),
            dict(Id="11", Balance="5.21"),
        ]
        key = self.save()
        self.roundtrip(key)
        self.assertEqual(
            [i["id"] for i in self.receipt["recentChanges"]["conflicts"]], ["11"]
        )

    def test_crash_in_last_phase(self):
        self.src.changes["Account"] = [dict(Id="1", status="Deleted")]

        def stop(path, params, *args):
            if path == "cdc" and self.src.requests:
                raise InterruptedError()
            return self.src(path, params, *args)

        with (
            patch.object(b, "connection", return_value=stop),
            self.assertRaises(InterruptedError),
        ):
            b.backup(self.db, "123", "sandbox", START, END, self.root / "unused")
        (run,) = qbo_recovery.pending(self.db)
        key, _ = qbo_recovery.recover(self.db, run["id"])
        db = self.roundtrip(key)
        self.assertEqual(self.receipt["recentChanges"]["state"], "partial")
        self.assertEqual(self.receipt["recentChanges"]["deleted"], 1)
        self.assertEqual(self.receipt["documents"]["saved"], 5)
        self.assertRaisesRegex(
            ValueError,
            "Recent QuickBooks changes conflict",
            qbo_migration.convert,
            db,
            key,
        )

    def test_index_can_never_overrule_the_original(self):
        self.save()
        path = self.folder / changes.FILE
        path.write_text(path.read_text().replace("391", "392"))
        key = b.c.store(self.db, b.c.QBO, self.folder)
        self.assertRaisesRegex(
            ValueError, "differ from the original", qbo_migration.convert, self.db, key
        )
