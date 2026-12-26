"""Manual exports must stay separate from both accounting and source evidence."""
import base64
from contextlib import closing
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import archive
import import_review
import portable
import qbo_backup
import qbo_migration
from capture import verified_files
from preservation import supplements
from tests.test_qbo_backup import START, END, FILE, Source, api, server


def entry(category="ChangeOrder", name="Export.csv", content=b"Ref,Amount\nA,100\n"):
    return dict(category=category, name=name, data=base64.b64encode(content).decode())


class Exports(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "imports").mkdir()
        self.db = self.enterContext(closing(archive.connect(self.root / "imports/archive.sqlite")))
        with patch.object(qbo_backup, "connection", return_value=Source()), patch.object(
            qbo_backup, "signed_file", return_value=FILE
        ):
            self.key, _ = qbo_backup.backup(self.db, "123", "sandbox", START, END, self.root / "token")

    def add(self, *entries, key=None):
        key = key or self.key
        return supplements.add(self.db, key, dict(capture=key, files=list(entries)))

    def test_roundtrip_versions_and_duplicates(self):
        first = dict(verified_files(self.db, self.key))
        a = entry(name="Office & site.csv")
        b = entry("TaxSummary", "Summary.csv", b"tax,rate\nB,0\n")
        key, added = self.add(a, a, b)
        self.assertEqual(added, 2)
        self.assertNotEqual(self.key, key)
        self.assertEqual(self.add(b, a)[0], key)
        self.assertEqual(self.add(a, key=key), (key, 0))
        self.assertEqual(self.add(b, key=self.add(a)[0])[0], key)
        self.assertEqual(dict(verified_files(self.db, self.key)), first)
        self.assertEqual(qbo_migration.convert(self.db, self.key)[0], qbo_migration.convert(self.db, key)[0])
        review = import_review.review(self.db, key)["receipt"]
        self.assertEqual(review["supplements"]["sourceCapture"], self.key)
        self.assertEqual(review["coverage"], import_review.review(self.db, self.key)["receipt"]["coverage"])
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            self.assertIn(b"Office &amp; site.csv", z.read("Start here.html"))
            self.assertEqual(json.loads(z.read("receipt.json"))["supplements"], review["supplements"])
        with closing(archive.connect(self.root / "clean.sqlite")) as restored:
            self.assertEqual(portable.import_zip(restored, stream, key), key)
            self.assertEqual(supplements.download(restored, key, 1)[0], base64.b64decode(a["data"]))
            self.assertEqual(supplements.download(restored, key, 2)[0], base64.b64decode(b["data"]))
            self.assertEqual(import_review.verify_workspace(restored, key, self.root)["journals"], 5)

    def test_latest_backup_selected_when_saved_within_same_second(self):
        key, _ = self.add(entry())
        self.db.execute("UPDATE captures SET captured='2026-01-01 12:00:00'")
        self.assertEqual([r[0] for r in import_review.captures(self.db)], [key, self.key])

    def test_invalid_or_mixed_batch_is_atomic(self):
        for invalid in (entry(name="../../sample.csv"), entry(name="data.html"), entry("Fake"),
                        entry(content=b""), dict(entry(), data="%%%")):
            with self.assertRaises(ValueError):
                self.add(entry(), invalid)
        with self.assertRaises(ValueError):
            supplements.add(self.db, self.key, dict(capture="f"*64, files=[entry()]))
        self.assertEqual(self.db.execute("select count(*) from captures").fetchone()[0], 1)

    def test_restore_rejects_tampered_supplement(self):
        key, _ = self.add(entry())
        source, modified = io.BytesIO(), io.BytesIO()
        portable.write_zip(self.db, key, source)
        with zipfile.ZipFile(source) as z, zipfile.ZipFile(modified, "w") as out:
            for name in z.namelist():
                out.writestr(name, b"tampered" if name.endswith(".csv") else z.read(name))
        with closing(archive.connect(self.root / "bad.sqlite")) as restored:
            with self.assertRaisesRegex(ValueError, "Damaged backup file"):
                portable.import_zip(restored, modified, key)

    def test_provision_api(self):
        with server.serve(self.root) as port:
            auth = api.issue(self.root, "setup", "provision")
            token = server.http(port, auth, "/imports/catalog")[0]["id"]
            req = dict(capture=self.key, files=[entry()])
            url = "/imports/supplements/" + token
            server.http(port, None, url, req, status=401)
            result = server.http(port, auth, url, req)
            self.assertEqual(result["added"], 1)
            child = "/imports/supplements/" + result["id"]
            self.assertEqual(server.http(port, auth, child + "/1"), base64.b64decode(entry()["data"]))
            server.http(port, auth, child + "/0", status=400)
            server.http(port, auth, child, req, status=400)
