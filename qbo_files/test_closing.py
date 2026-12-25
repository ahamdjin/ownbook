"""Manual US closing reports, with no credentials or connected backup."""

import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import archive
import qbo_migration
from migration import verify
from . import save
from .checks import report_header
from .postings import evidence
from .settlements import decorate
from .test_files import upload


class ClosingReports(TestCase):
    def setUp(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(path / "manual.sqlite")))
        ledger = (
            "Date,Transaction Type,Account,Debit,Credit,Name,Num\n"
            "2026-01-01,Invoice,AR,100,,A,1\n"
            "2026-01-01,Invoice,Sales,,100,A,1\n"
            "2026-01-02,Invoice,AR,100,,B,2\n"
            "2026-01-02,Invoice,Sales,,100,B,2\n"
            "2026-01-03,Payment,Bank,60,,A,3\n"
            "2026-01-03,Payment,AR,,60,A,3\n"
            "2026-01-04,Credit Memo,Sales,10,,B,4\n"
            "2026-01-04,Credit Memo,AR,,10,B,4\n"
        )
        self.files = {
            "Account List.csv": "Account,Type\nAR,Accounts Receivable\nSales,Income\nBank,Bank\n",
            "Journal.csv": "Journal\n" + ledger,
            "General Ledger.csv": ledger,
            "Trial Balance.csv": "Account,Debit,Credit\nAR,130,\nBank,60,\nSales,,190\n",
            "Open Invoices.csv": (
                "Customer,Date,Num,Open Balance\n"
                "A,2026-01-01,1,40\nB,2026-01-02,2,90\nTOTAL,,,130\n"
            ),
        }

    def run_import(self):
        return save(self.db, {
            "company": "Tests", "companyId": "111", "companyType": "sandbox",
            "from": "2026-01-01", "through": "2026-12-31", "confirmed": True,
            "files": [upload(k, v.encode()) for k, v in self.files.items()],
        })

    def test_reconcile_and_recheck(self):
        key, review = self.run_import()
        self.assertNotIn("blocked", review)
        self.assertEqual(review["closingBalances"], 4)
        journal, controls = qbo_migration.convert(self.db, key)
        verify(journal, controls, "journal-v1")
        modified = json.loads(controls)
        next(iter(modified["documents"].values()))["reportSettlement"]["amount"] = "2.01"
        with self.assertRaises(ValueError):
            verify(journal, json.dumps(modified).encode(), "journal-v1")
        self.assertEqual(self.run_import()[0], key)

    def test_equal_global_totals_wrong_contacts(self):
        name = "Open Invoices.csv"
        self.files[name] = self.files[name].replace(",40", ",41").replace(",90", ",89")
        self.assertIn("reconcile", self.run_import()[1]["blocked"])

    def test_one_cent_and_missing_report(self):
        name = "Open Invoices.csv"
        self.files[name] = self.files[name].replace(",130", ",130.01")
        self.assertIn("grand total", self.run_import()[1]["blocked"])
        del self.files[name]
        self.assertIn("Open Invoices", self.run_import()[1]["blocked"])

    def test_company_and_date(self):
        rows = [["Tests"], ["Open Invoices Report"], ["As of December 31, 2026"]]
        report_header(rows, dict(company="Tests", through="2026-12-31"), "Invoices")
        for company, end in [("Other", "2026-12-31"), ("Tests", "2026-11-30")]:
            with self.assertRaises(ValueError):
                report_header(rows, dict(company=company, through=end), "Invoices")

    def test_no_guessed_links(self):
        acts = [
            dict(imported=True, contact=1, id=i, num=str(i), day="2026-01-01",
                 kind=kind, links=[], balance=5000, detail={"reportSettlement":
                    dict(report="OpenInvoices", amount="50.00", through="2026-12-31")})
            for i, kind in enumerate(["Invoice", "Invoice", "Receipt", "Receipt"])
        ]
        decorate(acts)
        self.assertTrue(all(a["balance"] == 0 and not a["links"][0]["members"] for a in acts))

    def test_tax_requires_tax_account(self):
        rows = [("1", "2026-03-01", "SalesTaxPayment", n, dr, cr, "", "", "")
                for n, dr, cr in [("Bank", 0, 500), ("Loan", 500, 0)]]
        chart = {"Bank": {"AccountType": "Bank"}, "Loan": {"AccountType": "Other Current Liability"}}
        with self.assertRaisesRegex(ValueError, "Sales Tax"):
            evidence(rows, chart, True)
