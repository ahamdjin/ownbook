"""Offline recovery from sparse Intuit attachment records and expired links."""

import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import requests

import archive
import import_review
import portable
import source_documents
from tests.test_qbo_backup import START, END, Source, b, server, api, response

CSV = b"item,cost\nconsulting,150\n"
STALE = "https://fixture.intuit.com/original"
FRESH = "https://fixture.intuit.com/new"


class Documents(Source):
    def __init__(self):
        super().__init__()
        self.rows["Attachable"] = [dict(Id=str(i), sparse=True) for i in range(20, 24)]
        self.details = {
            "20": dict(
                FileName="Dépenses.csv",
                Size=len(CSV),
                TempDownloadUri=STALE,
                AttachableRef=[
                    dict(EntityRef=dict(type="Invoice", value="10")),
                    dict(EntityRef=dict(type="Customer", value="A")),
                ],
            ),
            "21": dict(
                Note="Supplier note",
                AttachableRef=[dict(EntityRef=dict(type="Vendor", value="V"))],
            ),
            "22": dict(FileName="unavailable.pdf", Size=700),
            "23": dict(Id="wrong", FileName="wrong.csv"),
        }

    def __call__(self, path, params, accept="application/json"):
        if path.startswith("attachable/"):
            uid = path.split("/")[1]
            return response(
                {"Attachable": {"Id": uid, "sparse": False, **self.details[uid]}}
            )
        if path == "download/20":
            self.calls.append(path)
            return response(FRESH.encode())
        if path.startswith("download/"):
            raise requests.Timeout("private URL omitted")
        return super().__call__(path, params, accept)


def file_get(url):
    if url == STALE:
        res = response(b"")
        res.status_code = 403
        res.raise_for_status()
    assert url == FRESH
    return CSV


def sample(db, root):
    source = Documents()
    folder = root / "fixture"
    folder.mkdir()
    capture = b.Capture(folder, "123", "sandbox", START, END, source)
    capture.meta["sample"] = True
    with patch.object(b, "signed_file", side_effect=file_get):
        capture.run()
    assert source.calls.count("download/20") == 1
    return b.c.store(db, b.c.QBO, folder)


class Recovery(unittest.TestCase):
    def test_restore_files_notes_and_failures(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = self.enterContext(closing(archive.connect(root / "a.sqlite")))
        key = sample(db, root)
        receipt = import_review.review(db, key)["receipt"]
        self.assertEqual(receipt["documents"], dict(saved=5, requested=7))
        self.assertNotIn("private URL", str(receipt))
        self.assertNotIn(STALE, str(receipt))
        index = {
            r["sourceId"]: r
            for r in receipt["documentIndex"]
            if r["entity"] == "Attachable"
        }
        self.assertTrue(index["20"]["refreshed"])
        self.assertEqual([r["title"] for r in index["20"]["links"]], ["I1", "Juniper"])
        self.assertEqual(index["21"]["state"], "note")
        self.assertEqual(
            {x["sourceId"] for x in receipt["documentErrors"]}, {"22", "23"}
        )
        self.assertNotIn("wrong.csv", str(receipt))
        self.assertEqual(
            next(c["state"] for c in receipt["coverage"] if c["name"] == "Attachable"),
            "partial",
        )
        zipfile = io.BytesIO()
        portable.write_zip(db, key, zipfile)
        books = root / "books"
        (books / "imports").mkdir(parents=True)
        with closing(archive.connect(books / "imports/archive.sqlite")) as db2:
            portable.import_zip(db2, zipfile, key)
            self.assertEqual(import_review.review(db2, key)["receipt"], receipt)
            verified = import_review.verify_workspace(db2, key, root)
            self.assertEqual(verified["journals"], 5)
            pos = index["20"]["index"]
            content, headers = source_documents.download(db2, key, pos)
            self.assertEqual(content, CSV)
            self.assertIn("D%C3%A9penses.csv", headers["Content-Disposition"])
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        with server.serve(books) as port:
            auth = api.issue(books, "setup", "provision")
            token = server.http(port, auth, "/imports/catalog")[0]["id"]
            route = "/imports/documents/" + token + "/"
            r = requests.get(
                f"http://127.0.0.1:{port}/api/v1" + route + str(pos),
                headers={"Authorization": "Bearer " + auth},
                timeout=10,
            )
            self.assertEqual(r.content, CSV)
            for i in (0, 9999, index["22"]["index"], index["21"]["index"]):
                server.http(port, auth, route + str(i), status=400)
        with db:
            db.execute(
                "UPDATE artifacts SET payload=? WHERE capture=? AND file LIKE 'files/%.bin'",
                (b"altered", key),
            )
        with self.assertRaisesRegex(ValueError, "Damaged artifact"):
            source_documents.download(db, key, pos)

    def test_unresolved_in_old_archive(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = self.enterContext(closing(archive.connect(root / "a.sqlite")))
        key = sample(db, root)
        rows = source_documents.index(
            db,
            key,
            {
                "attachable.jsonl": b'{"Id":"7","sparse":true}\n{"Id":"8","Note":"No file"}'
            },
        )
        self.assertEqual([r["state"] for r in rows], ["unavailable", "note"])

    def test_disallowed_storage_never_contacted(self):
        with patch.object(requests.Session, "get") as get:
            with self.assertRaisesRegex(ValueError, "File host"):
                b.signed_file("https://example.org/file")
            get.assert_not_called()
