"""Reusing a saved manual upload must be equivalent to uploading its original bytes."""

import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import qbo_backup
import qbo_files
import qbo_migration
import saved_uploads
import xero_files
import xero_migration
from connectors import QBO, XERO
from qbo_files.test_files import upload
from tests.test_qbo_backup import END, ENV, FILE, START, Source
from tests.test_xero_migration import fixture, store
from tests.xero_transport import TRIAL


class SavedUploads(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.enterContext(patch.dict(os.environ, ENV))
        self.enterContext(patch.object(qbo_backup, "connection", return_value=Source()))
        self.enterContext(patch.object(qbo_backup, "signed_file", return_value=FILE))
        self.api, meta = qbo_backup.backup(
            self.db, "123", "sandbox", START, END, self.root / "unused"
        )
        self.files = [
            upload("Customers.csv", b"Customer,Email\nJuniper,juniper@example.test\n")
        ]
        self.qbo = {
            "company": meta["company"],
            "companyId": "123",
            "companyType": "sandbox",
            "confirmed": True,
            "from": START,
            "through": END,
            "files": self.files,
        }
        self.local, _ = qbo_files.save(self.db, self.qbo)
        self.reuse = {
            "company": self.qbo["company"],
            "confirmed": True,
            "capture": self.api,
            "savedUpload": self.local,
        }

    def test_identity_and_period_are_enforced_on_the_server(self):
        for field, value in [
            ("companyId", "321"),
            ("companyType", "production"),
            ("company", "Other"),
            ("from", "2025-12-31"),
            ("through", "2026-03-30"),
        ]:
            with self.subTest(field=field):
                key, _ = qbo_files.save(self.db, {**self.qbo, field: value})
                with self.assertRaisesRegex(ValueError, "matching company"):
                    qbo_files.save(self.db, {**self.reuse, "savedUpload": key})
        self.assertEqual(
            [r["id"] for r in saved_uploads.available(self.db, self.api, QBO)],
            [self.local],
        )
        for change in (
            {"files": self.files},
            {"confirmed": False},
            {"replaceOriginal": "x"},
            {"capture": self.local},
            {"savedUpload": self.api},
        ):
            with self.assertRaises(ValueError):
                qbo_files.save(self.db, {**self.reuse, **change})

    def test_contact_enrichment_and_deduplication(self):
        before = qbo_migration.convert(self.db, self.api)
        uploads = saved_uploads.available(self.db, self.api, QBO)
        self.assertEqual(uploads[0]["files"], ["Customers.csv"])
        key, review = qbo_files.save(self.db, self.reuse)
        self.assertNotIn("blocked", review)
        direct = {
            "capture": self.api,
            "company": self.qbo["company"],
            "confirmed": True,
            "files": self.files,
        }
        self.assertEqual(qbo_files.save(self.db, direct)[0], key)
        self.assertEqual(
            qbo_files.save(self.db, {**self.reuse, "capture": key})[0], key
        )
        self.assertEqual(saved_uploads.available(self.db, key, QBO), [])
        self.assertEqual(qbo_migration.convert(self.db, key)[0], before[0])
        self.assertEqual(qbo_migration.convert(self.db, self.api), before)
        sha = review["originals"][0]["sha256"]
        self.assertEqual(
            qbo_files.original(self.db, key, sha)[0],
            qbo_files.original(self.db, self.local, sha)[0],
        )

    def test_damaged_original_never_reaches_destination(self):
        self.db.execute(
            "UPDATE artifacts SET payload=? WHERE capture=? AND file LIKE 'files/%.bin'",
            (b"tampered", self.local),
        )
        with self.assertRaisesRegex(ValueError, "Damaged artifact"):
            qbo_files.save(self.db, self.reuse)
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM captures").fetchone()[0], 2
        )

    def test_xero_tenant_boundary_and_duplicate_reuse(self):
        api = store(self.db, self.root / "xero", fixture())
        params = {
            "company": "Offline Xero demo",
            "confirmed": True,
            "companyId": "demo",
            "files": [upload("Trial Balance.csv", TRIAL)],
        }
        same, _ = xero_files.save(self.db, params)
        other, _ = xero_files.save(self.db, {**params, "companyId": "wrong"})
        self.assertEqual(
            [c["id"] for c in saved_uploads.available(self.db, api, XERO)], [same]
        )
        request = {
            "company": params["company"],
            "confirmed": True,
            "capture": api,
            "savedUpload": same,
        }
        for wrong in (other, self.local, self.api):
            with self.assertRaises(ValueError):
                xero_files.save(self.db, {**request, "savedUpload": wrong})
        with self.assertRaises(ValueError):
            qbo_files.save(self.db, {**self.reuse, "savedUpload": same})
        combined, _ = xero_files.save(self.db, request)
        self.assertEqual(
            xero_files.save(self.db, {**params, "capture": api})[0], combined
        )
        self.assertEqual(saved_uploads.available(self.db, combined, XERO), [])
        self.assertEqual(
            xero_migration.translate(self.db, combined)[0],
            xero_migration.translate(self.db, api)[0],
        )
