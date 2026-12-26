"""Synthetic customer and vendor credits, including a zero-cash application."""

import io
import json
import zipfile
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
from tests.sample_book import initialize_sample
import operations
import portable
import qbo_backup as b
import qbo_migration as q
from tests.test_qbo import link
from tests.test_qbo_backup import ENV, FILE, START, END, Source, api, server, crm


class CreditSource(Source):
    def __init__(self):
        super().__init__()
        self.rows["CreditMemo"] = [
            dict(
                Id="15",
                CustomerRef=dict(value="A"),
                TxnDate="2026-02-02",
                TotalAmt=200,
                Balance=40,
                RemainingCredit=40,
            )
        ]
        self.rows["VendorCredit"] = [
            dict(Id="16", VendorRef=dict(value="V"), TxnDate="2026-02-02", TotalAmt=100)
        ]
        self.rows["Payment"][0]["Line"][0]["Amount"] += 100
        self.rows["Payment"][0]["Line"].append(link("CreditMemo", "15", 100))
        self.rows["Invoice"][0]["Balance"] -= 100
        self.rows["Payment"].append(
            dict(
                Id="17",
                CustomerRef=dict(value="A"),
                TxnDate="2026-02-03",
                TotalAmt=0,
                UnappliedAmt=0,
                Line=[link("Invoice", "11", 60), link("CreditMemo", "15", 60)],
            )
        )
        self.rows["Invoice"][1]["Balance"] = 1789.99
        self.rows["Invoice"][1]["LinkedTxn"].append(dict(TxnType="Payment", TxnId="17"))
        self.rows["BillPayment"][0]["Line"] = [
            link("Bill", "13", 875),
            link("VendorCredit", "16", 75),
        ]
        self.rows["Bill"][0]["Balance"] = 75
        self.closing.update({"2": "3149.99", "3": "-6650", "4": "-50", "5": "800"})
        for report in self.reports.values():
            for uid, kind, party, account, debit, credit in [
                ("15", "Credit Memo", "A", "2", "", "200"),
                ("15", "Credit Memo", "A", "3", "200", ""),
                ("16", "Vendor Credit", "V", "4", "100", ""),
                ("16", "Vendor Credit", "V", "5", "", "100"),
                ("17", "Payment", "A", "", "", ""),
            ]:
                cells = [
                    dict(value="2026-02-03" if uid == "17" else "2026-02-02"),
                    dict(value=kind, id=uid),
                    dict(value=""),
                    dict(id=party),
                    dict(id=account),
                    dict(value=debit),
                    dict(value=credit),
                    dict(value=""),
                ]
                report["Rows"]["Row"].append(dict(type="Data", ColData=cells))


class CreditMigration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.source = CreditSource()

    def save(self):
        with patch.object(b, "connection", return_value=self.source):
            return b.backup(
                self.db, "123", "sandbox", START, END, self.root / "unused"
            )[0]

    def test_restore_reopen_and_use_remaining_credit(self):
        key = self.save()
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        db = self.enterContext(closing(archive.connect(self.root / "restored.sqlite")))
        portable.import_zip(db, stream, key)
        checked = self.root / "checked.sqlite"
        report = q.migrate(db, key, checked)
        self.assertEqual(report["journals"], 7)
        self.assertEqual(report["credit_applications"], 3)
        self.assertEqual(report["customer_credit_usd"], "40.00")
        self.assertEqual(report["vendor_credit_usd"], "25.00")
        self.assertEqual(report["calculated_credit_balances"], ["16"])
        self.assertEqual(report["open_invoices_usd"], "3189.99")
        self.assertEqual(report["open_bills_usd"], "75.00")
        snap = report["snapshot"]
        controls, _ = archive.read(db, snap)
        uid = operations.initialize(
            self.root, "Credit test", source=(db, snap, controls["qbo"]["roles"])
        )
        path = self.root / (uid + ".sqlite")

        def reopen():
            self.assertEqual(operations.check(path)["entries"], 7)
            state = operations.snapshot(path, START, END)
            self.assertEqual(state["reports"]["cash"]["closing"], 270001)
            return {a["num"]: a for a in state["acts"]}

        acts = reopen()
        self.assertNotIn("17", acts)
        self.assertEqual(acts["15"]["balance"], 4000)
        self.assertEqual(acts["16"]["balance"], 2500)
        self.assertEqual(acts["10"]["balance"], 140000)
        self.assertEqual(acts["11"]["balance"], 178999)
        self.assertEqual(acts["13"]["balance"], 7500)
        self.assertEqual(acts["12"]["balance"], 0)
        self.assertEqual(
            {m["num"] for m in acts["12"]["links"][0]["members"]}, {"10", "11", "15"}
        )
        for version, (credit, doc, amount) in enumerate(
            [("15", "11", "40"), ("16", "13", "25")]
        ):
            payload = dict(
                request="local-apply-" + credit,
                version=version,
                op="apply",
                id=acts[credit]["id"],
                allocations=[dict(id=acts[doc]["id"], amount=amount)],
            )
            operations.mutate(path, payload)
            operations.mutate(path, payload)
            acts = reopen()
            self.assertEqual(acts[credit]["balance"], 0)
        self.assertEqual(acts["11"]["balance"], 174999)
        self.assertEqual(acts["13"]["balance"], 5000)
        with closing(sqlite3.connect(checked)) as conn, conn:
            conn.execute("DELETE FROM source_credit_groups WHERE payment='17'")
        with self.assertRaisesRegex(ValueError, "credit applications"):
            q.migrate(db, key, checked)

    def test_failed_working_book_not_available(self):
        folder = self.root / "books"
        imports = folder / "imports"
        imports.mkdir(parents=True)
        key = self.save()
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with closing(archive.connect(imports / "archive.sqlite")) as db:
            portable.import_zip(db, stream, key)
        # The backup-only server no longer creates a sample ledger on startup.
        existing = folder / (initialize_sample(folder, "Existing company") + ".sqlite")
        before = existing.read_bytes()
        with patch.object(crm, "KEY", self.root / "none"), server.serve(folder) as port:
            setup = api.issue(folder, "setup", "provision")

            def call(route, body=None):
                return server.http(port, setup, "/imports/" + route, body)

            item = call("catalog")[0]
            with (
                patch.object(
                    operations,
                    "initialize",
                    side_effect=ValueError("fixture failed to reopen"),
                ),
                self.assertRaisesRegex(ValueError, "fixture failed"),
            ):
                call("verify/" + item["id"], {})
            self.assertIsNone(call("catalog")[0]["source"])
            self.assertTrue(call("download/" + item["id"]).startswith(b"PK"))
            verified = call("verify/" + item["id"], {})
            self.assertTrue(verified["workingBookVerified"])
            self.assertEqual(verified["credits"]["used"], "235.00")
            self.assertEqual(verified["credits"]["creditOnly"], 1)
            ready = call("catalog")[0]
            self.assertEqual(ready["credits"], verified["credits"])
            self.assertIsNotNone(ready["source"])
            bundle = io.BytesIO(call("download/" + item["id"]))
            with zipfile.ZipFile(bundle) as zipped:
                checked = json.loads(zipped.read("receipt.json"))[
                    "workspaceVerification"
                ]
                self.assertEqual(checked["openInvoices"], "3189.99")
                self.assertEqual(checked["openBills"], "75.00")
                self.assertEqual(checked["creditApplications"]["17"]["cash"], "0.00")
                self.assertEqual(
                    checked["credits"]["available"]["VendorCredit"], "25.00"
                )
            with closing(archive.connect(self.root / "fresh.sqlite")) as fresh:
                portable.import_zip(fresh, bundle, key)
                import import_review

                self.assertIsNone(import_review.checked_receipt(fresh, key))
            self.assertEqual(list(folder.glob("*.sqlite")), [existing])
            self.assertEqual(existing.read_bytes(), before)

    def test_refuse_inconsistent_links(self):
        for problem, error in [
            ("wrong party", "wrong party"),
            ("bad reverse link", "Credit links disagree"),
            ("balance", "credit balance"),
            ("duplicate", "Duplicate"),
            ("unexplained", "allocations"),
            ("missing", "Unknown credit"),
            ("overused", "over-applied"),
        ]:
            with self.subTest(problem=problem):
                self.source = CreditSource()
                rows = self.source.rows
                if problem == "bad reverse link":
                    rows["CreditMemo"][0]["LinkedTxn"] = [
                        dict(TxnType="Payment", TxnId="999")
                    ]
                if problem == "wrong party":
                    rows["CreditMemo"][0]["CustomerRef"]["value"] = "B"
                if problem == "balance":
                    rows["CreditMemo"][0]["RemainingCredit"] = 39.99
                if problem == "duplicate":
                    rows["Payment"][0]["Line"].append(link("CreditMemo", "15", 1))
                if problem == "unexplained":
                    rows["BillPayment"][0]["Line"][1]["Amount"] = 74.99
                if problem == "missing":
                    rows["Payment"][1]["Line"][1]["LinkedTxn"][0]["TxnId"] = "991"
                if problem == "overused":
                    rows["CreditMemo"][0]["TotalAmt"] = 100
                with self.assertRaisesRegex(ValueError, error):
                    q.migrate(self.db, self.save(), self.root / "bad.sqlite")
                self.assertFalse((self.root / "bad.sqlite").exists())
