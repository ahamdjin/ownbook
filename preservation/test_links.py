"""Round-trip separate by-ID records without changing the ledger inputs."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import import_review
import portable
import qbo_backup as b
import qbo_migration
import qbo_recovery
from capture import verified_files
from preservation import links
from tests.test_qbo_backup import END, FILE, START, Source, api, response, server
from tests.test_qbo_reads import failure


class MissingLinked(Source):
    def __init__(self):
        super().__init__()
        self.lookups = []
        self.rows["Attachable"][0]["AttachableRef"] += [
            {"EntityRef": {"type": "Invoice", "value": "95"}},
            {"EntityRef": {"type": "Estimate", "value": "95"}},
        ]
        self.by_id = {
            "invoice/95": {
                "Invoice": {
                    "Id": "95",
                    "DocNumber": "INV-095",
                    "SyncToken": "6",
                    "TotalAmt": 1800,
                    "CustomerRef": {"value": "97"},
                    "CustomField": [
                        {
                            "DefinitionId": "8",
                            "Name": "Job code",
                            "StringValue": "00032",
                        }
                    ],
                    "LinkedTxn": [{"TxnType": "Payment", "TxnId": "96"}],
                }
            },
            "estimate/95": {
                "Estimate": {
                    "Id": "95",
                    "DocNumber": "Q-095",
                    "SyncToken": "1",
                    "LinkedTxn": [{"TxnType": "Invoice", "TxnId": "95"}],
                }
            },
            "customer/97": {
                "Customer": {"Id": "97", "DisplayName": "Oak Studio", "Active": False}
            },
            "payment/96": {
                "Payment": {
                    "Id": "96",
                    "SyncToken": "1",
                    "Line": [{"LinkedTxn": [{"TxnType": "Invoice", "TxnId": "95"}]}],
                }
            },
        }

    def __call__(self, path, params, *args):
        if path in self.by_id:
            self.lookups.append((path, params))
            return response(self.by_id[path])
        return super().__call__(path, params, *args)


class LinkedRecords(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "db.sqlite")))
        self.source = MissingLinked()
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))

    def save(self, get=None):
        with patch.object(b, "connection", return_value=get or self.source):
            key, self.meta = b.backup(
                self.db, "123", "sandbox", START, END, self.root / "unused"
            )
        return key

    def restore(self, key):
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        self.zip = self.enterContext(zipfile.ZipFile(stream))
        self.books = self.root / "new"
        path = self.books / "imports"
        path.mkdir(parents=True)
        db = self.enterContext(closing(archive.connect(path / "archive.sqlite")))
        self.assertEqual(portable.import_zip(db, stream, key), key)
        self.assertEqual(
            dict(verified_files(self.db, key)), dict(verified_files(db, key))
        )
        self.receipt = import_review.review(db, key)["receipt"]
        self.assertEqual(
            json.loads(self.zip.read("receipt.json"))["recordLinks"],
            self.receipt["recordLinks"],
        )
        self.entries = import_review.review(db, key, link_entries=True)
        self.assertEqual(
            self.entries,
            list(
                map(
                    json.loads, self.zip.read("Browse/Links/records.jsonl").splitlines()
                )
            ),
        )
        return db

    def test_by_id_custom_fields_files_cycles_and_provision_api(self):
        key = self.save()
        db = self.restore(key)
        self.assertCountEqual(
            [p for p, _ in self.source.lookups], list(self.source.by_id)
        )
        self.assertEqual(self.receipt["recordLinks"]["unresolved"], 0)
        self.assertEqual(self.receipt["recordLinks"]["recovered"], 4)
        self.assertEqual(self.receipt["recordLinks"]["recoveredLinks"], 6)
        self.assertEqual(self.receipt["documents"]["saved"], 8)
        self.assertEqual(self.meta["counts"]["Invoice"], 2)
        self.assertEqual(self.meta["counts"]["Payment"], 1)
        self.assertTrue(self.receipt["recordLinks"]["blocksImport"])
        self.assertRaisesRegex(
            ValueError, "recovered by ID", qbo_migration.convert, db, key
        )
        doc = next(
            d for d in self.receipt["documentIndex"] if d["entity"] == "Attachable"
        )
        self.assertEqual(
            [row["title"] for row in doc["links"]], ["I1", "INV-095", "Q-095"]
        )
        (field,) = import_review.review(db, key, field_entries=True)
        self.assertEqual(
            (field["file"], field["pointer"], field["values"]),
            (links.FILE, "/data/CustomField/0", {"StringValue": "00032"}),
        )
        page = self.zip.read("Browse/Other/linked_records-1.html")
        self.assertIn(b"Browse/Documents/index.html#file-", page)
        self.assertIn(b"Oak Studio", page)
        self.assertIn(b"Browse/Other/attachable-1.html#row-1", page)
        self.assertIn(
            b"linked_records-1.html#row-",
            self.zip.read("Browse/Other/attachable-1.html"),
        )
        with server.serve(self.books) as port:
            auth = api.issue(self.books, "setup", "provision")
            token = server.http(port, auth, "/imports/catalog")[0]["id"]
            self.assertEqual(
                server.http(port, auth, "/imports/links/" + token), self.entries
            )
            self.assertFalse(list(self.books.glob("*.sqlite")))

    def test_wrong_id_denial_and_unsupported_type_never_bound(self):
        self.source.by_id["invoice/95"]["Invoice"]["Id"] = "111"
        self.source.rows["Attachable"][0]["AttachableRef"].extend(
            [
                {"EntityRef": {"type": "New<Type>", "value": "95"}},
                {"EntityRef": {"type": "Invoice", "value": "../333"}},
            ]
        )

        def get(path, params, *args):
            if path == "estimate/95":
                raise failure(403)
            return self.source(path, params, *args)

        key = self.save(get)
        self.restore(key)
        self.assertEqual(self.receipt["recordLinks"]["unresolved"], 4)
        self.assertEqual(self.receipt["recordLinks"]["recovered"], 0)
        self.assertEqual(len(self.source.lookups), 1)
        self.assertNotIn("secret", str(self.receipt))
        self.assertIn(b"New&lt;Type&gt;", self.zip.read("Browse/Links/index.html"))
        self.assertEqual(self.meta["datasets"][links.NAME]["state"], "unavailable")

    def test_missing_pdf_retry_requires_same_version(self):
        self.source.failed.add("invoice/95/pdf")
        key = self.save()
        self.assertEqual(self.meta["documents"]["saved"], 7)
        self.source.failed.clear()
        with patch.object(b, "connection", return_value=self.source):
            fixed, meta = qbo_recovery.retry_files(
                self.db, key, "123", self.root / "unused"
            )
            self.assertNotEqual(key, fixed)
            self.assertEqual(meta["documents"]["saved"], 8)
            self.source.by_id["invoice/95"]["Invoice"]["SyncToken"] = "7"
            _, meta = qbo_recovery.retry_files(
                self.db, key, "123", self.root / "unused"
            )
            self.assertEqual(meta["documents"]["saved"], 7)

    def test_interruption_keeps_response_and_index_without_new_request(self):
        def stop(path, params, *args):
            if path == "customer/97":
                raise InterruptedError
            return self.source(path, params, *args)

        with self.assertRaises(InterruptedError):
            self.save(stop)
        (run,) = qbo_recovery.pending(self.db)
        with patch.object(b, "connection", side_effect=AssertionError):
            recovered, meta = qbo_recovery.recover(self.db, run["id"])
            self.assertTrue(meta["incompleteRecords"])
            self.restore(recovered)
            self.assertEqual(self.receipt["recordLinks"]["recovered"], 2)
            self.assertIn(
                "Invoice-95.pdf", {e["name"] for e in self.receipt["documentErrors"]}
            )

    def test_aliases_repeated_line_pointers_and_duplicate_id(self):
        sample = {
            "bill.jsonl": b'{"Id":"1","Line":[{"LinkedTxn":[{"TxnType":"BillPaymentCheck","TxnId":"4"}]},{"LinkedTxn":{"TxnType":"BillPaymentCheck","TxnId":"4"}}]}',
            "bill_payment.jsonl": b'{"Id":"4"}\n{"Id":"4"}',
        }
        coverage = [
            dict(kind="entity", name=n, files=[qbo_migration.filename(n)])
            for n in ("Bill", "BillPayment")
        ]
        summary, rows = links.index(sample, coverage, True)
        self.assertEqual(summary["unresolved"], 2)
        self.assertEqual({x["state"] for x in rows}, {"ambiguous"})
        self.assertEqual(
            {x["pointer"] for x in rows}, {"/Line/0/LinkedTxn/0", "/Line/1/LinkedTxn"}
        )

    def test_nonposting_recovery_does_not_change_journals_and_replays_evidence(self):
        self.source.rows["Attachable"][0]["AttachableRef"] = [
            {"EntityRef": {"type": "Estimate", "value": "95"}}
        ]
        self.source.by_id["estimate/95"]["Estimate"]["LinkedTxn"] = []
        key = self.save()
        db = self.restore(key)
        self.assertFalse(self.receipt["recordLinks"]["blocksImport"])
        self.assertEqual(
            import_review.verify_workspace(db, key, self.root)["journals"], 5
        )
        folder = self.root / "evidence"
        folder.mkdir()
        for path, data in verified_files(db, key):
            output = folder / path
            output.parent.mkdir(exist_ok=True)
            output.write_bytes(
                data.replace(b"Q-095", b"Q-096") if path == links.FILE else data
            )
        changed = b.c.store(self.db, b.c.QBO, folder)
        self.assertRaisesRegex(
            ValueError,
            "Recovered records differ",
            qbo_migration.convert,
            self.db,
            changed,
        )

    def test_report_only_reference_is_saved(self):
        self.source.rows["Attachable"] = []
        self.source.reports["TransactionList"] = {
            "Header": {},
            "Columns": {"Column": [{"ColTitle": "Transaction Type"}]},
            "Rows": {"Row": [{"ColData": [{"id": "95", "value": "Invoice"}]}]},
        }
        key = self.save()
        self.restore(key)
        self.assertTrue(
            any(
                e["source"]["type"] == "TransactionList"
                and e["target"]["title"] == "INV-095"
                for e in self.entries
            )
        )
