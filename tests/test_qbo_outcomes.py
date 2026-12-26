"""A mixed backup must explain every record without posting voids or credit-only applications."""

import copy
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
import operations
import portable
import qbo_backup as b
import qbo_migration as q
from tests.test_qbo_aging import AgingSource
from tests.test_qbo_backup import ENV, FILE, START, END
from tests.test_qbo_history import History


class MixedSource(AgingSource):
    def __init__(self):
        super().__init__()
        for i, kind in enumerate(
            ("Invoice", "Payment", "BillPayment", "SalesReceipt"), 100
        ):
            row = dict(
                Id=str(i),
                DocNumber=f"VOID-{i}",
                TxnDate="2026-02-10",
                PrivateNote="Voided: do not send",
                TotalAmt=0,
                Line=[],
            )
            if kind == "Invoice":
                row.update(
                    Balance=0, Line=[dict(Amount=0, SalesItemLineDetail={"Qty": 0})]
                )
            elif kind == "Payment":
                row.update(UnappliedAmt=0)
            self.rows.setdefault(kind, []).append(row)
        self.rows["Invoice"].insert(
            0,
            dict(
                Id="104",
                DocNumber="NEXT-104",
                TotalAmt=2400,
                Balance=2400,
                TxnDate="2026-04-01",
                CustomerRef={"value": "A"},
            ),
        )
        for report in self.reports.values():
            row = copy.deepcopy(report["Rows"]["Row"][0])
            c = row["ColData"]
            c[0]["value"] = "2026-02-10"
            c[1] = {"value": "Invoice", "id": "100"}
            c[2]["value"] = "VOID-100"
            c[4] = {}
            c[5] = {"value": ".00"}
            c[6] = {"value": ""}
            report["Rows"]["Row"].append(row)


class Outcomes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.src = MixedSource()
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))

    def save(self):
        with patch.object(b, "connection", return_value=self.src):
            return b.backup(
                self.db, "123", "sandbox", START, END, self.root / "unused"
            )[0]

    def test_mixed_restore(self):
        key = self.save()
        self.assertIsNone(
            import_review.review(self.db, key)["receipt"]["transactionIndex"]
        )
        proof = import_review.verify_workspace(self.db, key, self.root)
        counts = {"posted": 7, "creditApplied": 1, "voided": 4, "afterCutoff": 1}
        self.assertEqual(proof["transactionCounts"], counts)
        self.assertEqual(proof["open_invoices_usd"], "3189.99")
        self.assertEqual(proof["open_bills_usd"], "75.00")
        index = import_review.review(self.db, key)["receipt"]["transactionIndex"]
        self.assertEqual(index["counts"], counts)
        self.assertEqual(len(index["records"]), 6)
        for item in index["records"]:
            r = import_review.review(self.db, key, item["file"], record=item["record"])
            self.assertEqual(json.loads(r["rows"][0])["Id"], item["id"])
        out = io.BytesIO()
        portable.write_zip(self.db, key, out)
        with zipfile.ZipFile(out) as z:
            check = json.loads(z.read("receipt.json"))["workspaceVerification"]
            complete = check["transactionIndex"]
            self.assertEqual(len(complete["records"]), 13)
            self.assertEqual(complete["counts"], counts)
            self.assertEqual(
                next(r["outcome"] for r in complete["records"] if r["id"] == "17"),
                "creditApplied",
            )
            self.assertIn(b"VOID-100", z.read("capture/invoice.jsonl"))
            self.assertEqual(len(check["creditApplications"]), 3)
        out.seek(0)
        db = self.enterContext(closing(archive.connect(self.root / "restored.sqlite")))
        portable.import_zip(db, out, key)
        self.assertIsNone(import_review.review(db, key)["receipt"]["transactionIndex"])
        stage = self.root / "recheck"
        stage.mkdir()
        new = import_review.verify_workspace(db, key, stage)
        self.assertEqual(new["transactionCounts"], counts)
        controls, _ = archive.read(db, new["snapshot"])
        book = operations.initialize(
            stage, "Mixed", source=(db, new["snapshot"], controls["qbo"]["roles"])
        )
        acts = operations.snapshot(stage / (book + ".sqlite"), START, END)["acts"]
        self.assertEqual({a["num"] for a in acts}, {str(i) for i in range(10, 17)})

    def test_prior_void(self):
        self.src = History()
        self.src.rows["Invoice"].append(
            dict(
                Id="205",
                TxnDate="2025-10-05",
                PrivateNote="Voided",
                Balance=0,
                TotalAmt=0,
                Line=[],
            )
        )
        proof = import_review.verify_workspace(self.db, self.save(), self.root)
        self.assertEqual(proof["history"]["transactions"], 0)
        self.assertEqual(proof["journals"], 5)
        self.assertEqual(proof["transactionCounts"], dict(posted=5, voided=1))

    def test_nonzero_report(self):
        self.src.reports["GeneralLedger"]["Rows"]["Row"][-1]["ColData"][6]["value"] = (
            "0.01"
        )
        self.assertRaisesRegex(
            ValueError, "monetary posting", q.convert, self.db, self.save()
        )

    def test_zero_must_have_evidence(self):
        self.src.rows["Invoice"][-1]["PrivateNote"] = "Please void later"
        for report in self.src.reports.values():
            report["Rows"]["Row"].pop()
        self.assertRaisesRegex(
            ValueError, "Missing or unsupported.*Invoice.*100", q.convert, self.db, self.save()
        )

    def test_status_without_note(self):
        self.src.rows["Payment"][-1].update(PrivateNote="", TxnStatus="Voided")
        self.assertEqual(
            len(json.loads(q.convert(self.db, self.save())[1])["qbo"]["voided"]), 4
        )

    def test_zero_lines_and_links(self):
        for bad in (
            dict(Balance=1),
            dict(Line=[dict(Amount=1)]),
            dict(Line=[dict(Amount=0, SalesItemLineDetail={"Qty": 1})]),
            dict(LinkedTxn=[dict(TxnId="12", TxnType="Payment")]),
            dict(TxnTaxDetail={"TotalTax": "0.01"}),
        ):
            with self.subTest(bad=bad):
                self.src = MixedSource()
                self.src.rows["Invoice"][-1].update(bad)
                self.assertRaisesRegex(
                    ValueError, "Review voided", q.convert, self.db, self.save()
                )

    def test_reverse_link(self):
        self.src.rows["Payment"][0]["Line"][0]["LinkedTxn"][0]["TxnId"] = "100"
        self.assertRaisesRegex(
            ValueError, "still links", q.convert, self.db, self.save()
        )

    def test_mismatched_zero_report(self):
        self.src.reports["JournalReport"]["Rows"]["Row"][-1]["ColData"][0]["value"] = (
            "2026-02-11"
        )
        self.assertRaisesRegex(
            ValueError, "conflicts with report", q.convert, self.db, self.save()
        )

    def test_deleted_not_void(self):
        self.src.rows["Invoice"][-1]["status"] = "Deleted"
        self.assertRaisesRegex(
            ValueError,
            "Missing QBO account|Missing or unsupported",
            q.convert,
            self.db,
            self.save(),
        )
