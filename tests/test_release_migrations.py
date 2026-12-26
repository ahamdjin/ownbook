"""Offline company profiles. No provider access or user workspace writes."""
import base64
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from openpyxl import load_workbook

import archive
import import_review
import portable
from qbo_files import save
from qbo_files.test_files import fixture as quickbooks, upload
from tests.test_xero_migration import fixture as xero, store


class CompanyProfiles(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "captures.sqlite")))

    def check(self, key, journals):
        report = import_review.verify_workspace(self.db, key, self.root)
        self.assertTrue(report["workingBookVerified"])
        self.assertEqual(report["journals"], journals)

    def test_retail_bulk_penny_expenses(self):
        # Split $1,400 rent into 201 expense transactions without changing trial totals.
        data = quickbooks()
        data.update(company="Café & Co, LLC", companyId="771106")
        original = io.BytesIO(base64.b64decode(data["files"][0]["data"]))
        out = io.BytesIO()
        with zipfile.ZipFile(original) as src, zipfile.ZipFile(out, "w") as dest:
            for name in src.namelist():
                raw = src.read(name)
                if name.endswith(".xlsx"):
                    sheet = load_workbook(io.BytesIO(raw)).active
                    sheet["A1"] = data["company"]
                    rows = list(sheet.values)
                    for idx, row in enumerate(rows, 1):
                        if row[0] == "T105":
                            sheet.cell(idx, 8 if row[7] else 9).value = 1398
                    sheet.delete_rows(sheet.max_row)
                    for i in range(200):
                        common = [f"EXP{i}", "2026-12-08", "Expense", f"E-{i}", "Müller, A.", "Fees"]
                        sheet.append(common + ["Rent", 0.01, None])
                        sheet.append(common + ["Checking", None, 0.01])
                    sheet.append(["TOTAL"])
                    book = io.BytesIO()
                    sheet.parent.save(book)
                    raw = book.getvalue()
                dest.writestr(name, raw)
        data["files"][0] = upload("QuickBooks.zip", out.getvalue())
        key, report = save(self.db, data)
        self.assertNotIn("blocked", report)
        self.check(key, 206)
        self.assertEqual(save(self.db, data)[0], key)

    def test_xero_separate_supplier_and_customer(self):
        rows = xero()
        rows["contacts"][0].update(Name="Atelier Étoile", IsSupplier=False)
        rows["contacts"].append(dict(ContactID="supplier", Name="東京商店", IsSupplier=True))
        rows["invoices"][1]["Contact"]["ContactID"] = "supplier"
        rows["invoices"][1].update(Total=55.09, AmountDue=55.09)
        debit, credit = rows["journals-2026-01"][2]["JournalLines"]
        debit["NetAmount"], credit["NetAmount"] = 55.09, -55.09
        self.check(store(self.db, self.root / "trade", rows), 4)

    def test_non_usd_invoices_preserved_without_posting(self):
        # Public GET /Invoices examples from XeroAPI/Xero-OpenAPI, reduced to
        # reference, currency, status and outstanding amount for offline runs.
        rows = xero()
        for number, status, due in [(1,"VOIDED",0),(2,"PAID",0),(3,"AUTHORISED",115)]:
            rows["invoices"].append(dict(InvoiceID=str(number), InvoiceNumber=f"INV-{number:04}",
                Type="ACCREC", CurrencyCode="NZD", Status=status, AmountDue=due))
        self.reject_and_recover(rows)

    def reject_and_recover(self, rows):
        key = store(self.db, self.root / "fx", rows)
        with self.assertRaisesRegex(ValueError, "currency"):
            import_review.verify_workspace(self.db, key, self.root)
        self.assertFalse(self.db.execute("SELECT 1 FROM workspace_checks").fetchall())
        backup = io.BytesIO()
        portable.write_zip(self.db, key, backup)
        with zipfile.ZipFile(backup) as z:
            name, = [n for n in z.namelist() if n.endswith("invoices.jsonl")]
            self.assertEqual([json.loads(line) for line in z.read(name).splitlines()], rows["invoices"])
