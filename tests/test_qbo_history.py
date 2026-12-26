"""Opening history, cross-period payments and year-end presentation. Local fixtures only."""

import copy
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing

import archive
import import_review
import operations
import portable
import qbo_backup as b
import qbo_migration as q
from tests.test_qbo_backup import Source, response, ENV, FILE, END

FROM = "2026-02-01"


class History(Source):
    def __init__(self, day="2026-01-10"):
        super().__init__()
        self.day = day
        self.initial = {}
        self.opening = {"2": "4500", "3": "-4500", "4": "-950", "5": "900", "6": "50"}
        self.month = "January"
        self.rows["Invoice"][0]["TxnDate"] = day
        self.rows["Bill"][0]["TxnDate"] = day
        self.rows["Account"].append(
            dict(
                Id="8",
                Name="Retained earnings",
                AccountType="Equity",
                AccountSubType="RetainedEarnings",
            )
        )
        for r in self.reports.values():
            for row in r["Rows"]["Row"]:
                if row["ColData"][1]["id"] in ("10", "13"):
                    row["ColData"][0]["value"] = day
        self.bad_continuation = False
        self.header = None

    def __call__(self, path, params, accept="application/json"):
        if path == "companyinfo/123":
            return response(
                dict(
                    CompanyInfo=dict(
                        CompanyName="History fixture", FiscalYearStartMonth=self.month
                    )
                )
            )
        if path == "reports/TrialBalance" and params["end_date"] < self.day:
            with patch.object(self, "opening", self.initial):
                return super().__call__(path, params, accept)
        reply = super().__call__(path, params, accept)
        if path not in ("reports/JournalReport", "reports/GeneralLedger"):
            return reply
        data = reply.json()
        rows = [
            row
            for row in data["Rows"]["Row"]
            if params["start_date"] <= row["ColData"][0]["value"] <= params["end_date"]
        ]
        data["Rows"] = {"Row": rows} if rows else {}
        if not rows:
            data["Header"]["Option"] = [dict(Name="NoReportData", Value="true")]
        if path.endswith("JournalReport"):
            del data["Header"]["ReportBasis"]
            if self.header:
                data["Header"]["ReportBasis"] = self.header
            if rows:
                # Intuit's public JournalReport uses a placeholder on continuation lines.
                rows[1]["ColData"][0]["value"] = "0-00-00"
                rows[1]["ColData"][1]["value"] = ""
                if self.bad_continuation:
                    rows[1]["ColData"][1]["id"] = "bogus"
        return response(data)


class OpeningHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.src = History()

    def save(self):
        with patch.object(b, "connection", return_value=self.src):
            return b.backup(self.db, "123", "sandbox", FROM, END, self.root / "unused")

    def test_restore_and_open(self):
        key, meta = self.save()
        self.assertEqual(meta["counts"]["JournalReport"], 2)
        self.assertEqual(meta["counts"]["ProfitAndLoss"], 1)
        receipt = import_review.review(self.db, key)["receipt"]
        self.assertEqual(receipt["period"], [FROM, END])
        self.assertEqual(receipt["historyFrom"], self.src.day)
        self.assertIn("HistoryTrialBalance", [r["name"] for r in receipt["coverage"]])
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        new = self.enterContext(closing(archive.connect(self.root / "restored.sqlite")))
        stream.seek(0)
        portable.import_zip(new, stream, key)
        report = q.migrate(new, key, self.root / "check.sqlite")
        self.assertEqual(report["history"]["transactions"], 2)
        self.assertEqual(report["journals"], 5)
        self.assertEqual(report["allocations"], 3)
        self.assertEqual(
            (report["open_invoices_usd"], report["open_bills_usd"]),
            ("3349.99", "150.00"),
        )
        snapshot = new.execute("SELECT id FROM sources").fetchone()[0]
        controls, _ = archive.read(new, snapshot)
        uid = operations.initialize(
            self.root, "History test", source=(new, snapshot, controls["qbo"]["roles"])
        )
        book = self.root / (uid + ".sqlite")
        self.assertEqual(operations.check(book)["entries"], 5)
        state = operations.snapshot(book, FROM, END)
        self.assertEqual(state["reports"]["pl"], dict(Income=235000, Expenses=0))
        self.assertEqual(state["reports"]["cash"]["closing"], 270001)
        self.assertEqual(len(state["acts"]), 5)

    def test_cross_year(self):
        self.src = History("2025-03-01")
        self.src.opening = {"2": "4500", "4": "-950", "8": "-3550"}
        self.src.closing = {
            "1": "2700.01",
            "2": "3349.99",
            "3": "-2350",
            "4": "-150",
            "8": "-3550",
        }
        key, meta = self.save()
        self.assertEqual(meta["counts"]["JournalReport"], 3)
        report = q.migrate(self.db, key, self.root / "cross.sqlite")
        self.assertEqual(len(report["rollovers"]), 2)
        self.assertEqual(report["journals"], 5)
        self.src.month = "February"
        with self.assertRaisesRegex(ValueError, "Opening trial"):
            q.convert(self.db, self.save()[0])

    def test_reject_hidden_or_unexplained_history(self):
        self.src.initial = {"1": "2", "8": "-2"}
        with self.assertRaisesRegex(ValueError, "Opening balances before"):
            q.convert(self.db, self.save()[0])
        self.src.initial = {}
        self.src.opening.update({"2": "4499.99", "3": "-4499.99"})
        with self.assertRaisesRegex(ValueError, "Opening trial"):
            q.convert(self.db, self.save()[0])

    def test_natural_ledger_and_zero_rows(self):
        gl = self.src.reports["GeneralLedger"]
        gl["Columns"] = copy.deepcopy(gl["Columns"])
        cols = gl["Columns"]["Column"]
        cols[5:7] = [dict(ColTitle="Amount", ColType="subt_nat_amount")]
        for row in gl["Rows"]["Row"]:
            cells = row["ColData"]
            amount = float(cells[5]["value"]) - float(cells[6]["value"])
            if cells[4]["id"] in ("3", "4"):
                amount = -amount
            cells[5:7] = [dict(value=str(amount))]
        for name in ("GeneralLedger", "JournalReport"):
            report = self.src.reports[name]

            row = copy.deepcopy(report["Rows"]["Row"][0])
            cells = row["ColData"]
            cells[1] = dict(id="199", value="Inventory Starting Value")
            cells[5] = dict(value=".00")
            report["Rows"]["Row"].append(row)
        report = q.migrate(self.db, self.save()[0], self.root / "natural.sqlite")
        self.assertEqual(report["journals"], 5)
        self.assertEqual([r["id"] for r in report["archive_only_report_rows"]], ["199"])
        gl["Rows"]["Row"][0]["ColData"][5]["value"] = "-4500"
        with self.assertRaisesRegex(ValueError, "disagree"):
            q.convert(self.db, self.save()[0])
        cols[5]["ColType"] = "OtherAmount"
        with self.assertRaisesRegex(ValueError, "columns"):
            q.convert(self.db, self.save()[0])

    def test_reject_unverifiable_journal(self):
        self.src.bad_continuation = True
        with self.assertRaisesRegex(ValueError, "continuation"):
            q.convert(self.db, self.save()[0])
        self.src.bad_continuation = False
        self.src.header = "Cash"
        with self.assertRaisesRegex(ValueError, "basis"):
            q.convert(self.db, self.save()[0])
