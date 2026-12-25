"""Independent report inventory and cell checks through the restored source viewer."""
import base64
import csv
import io
import json
from contextlib import closing
from unittest import TestCase
from zipfile import ZipFile

from openpyxl import load_workbook

import archive
import import_review
import portable
import qbo_files
import xero_files
from preservation.report_fields import inspect
from preservation.test_import_audit import open_report, statement
from preservation.test_manual_integrity import books
from preservation.test_migration_checks import add, example, split


def source_rows(name, raw):
    if name.endswith(".zip"):
        with ZipFile(io.BytesIO(raw)) as files:
            for member in files.namelist():
                yield from source_rows(member, files.read(member))
    elif name.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            for sheet in wb:
                yield name + " / " + sheet.title, [
                    ["" if v is None else str(v) for v in row] for row in sheet.values]
        finally:
            wb.close()
    else:
        yield name, list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))


def comparable(rows):
    # Blank trailing cells can be elided by different spreadsheet readers.
    for row in rows:
        values = list(row)
        while values and not values[-1]:
            values.pop()
        yield values


class ReportContract(TestCase):
    def test_all_manual_reports(self):
        q = open_report()
        add(q, "Unpaid Bills.csv", "Num,Amount,Open Balance,Amount Paid\nB-138,950,950,0\n")
        add(q, "Vendors.csv", "Vendor,Email,Phone\nCedar Office,v@example.com,00097\n")
        x = split(True)
        add(x, "Contacts.csv", "ContactName,EmailAddress,ContactID\nMaple,a@example.com,00097\n")
        add(x, "Items.csv", "ItemCode,ItemName,SalesUnitPrice,SalesAccount\n00097,Consult,12.50,400\n")
        for provider, payloads, required in (
            (qbo_files, [q, statement(books, 75)], "Account Customer Vendor Item Journal GeneralLedger TrialBalance OpenInvoices UnpaidBills Applications BankReconciliation"),
            (xero_files, [x, statement(example, 200)], "Accounts Contacts Items Invoices Bills Allocations Journal TrialBalance BankReconciliation"),
        ):
            kinds = set()
            for p in payloads:
                add(p, "Extra.csv", "External ID,Note,Note\n00097,Æsir,東京\n")
                expected = {name: rows for f in p["files"] for name,rows in
                            source_rows(f["name"], base64.b64decode(f["data"]))}
                with self.subTest(provider=provider.__name__, company=p["company"]), \
                        closing(archive.connect(":memory:")) as db, closing(archive.connect(":memory:")) as dest:
                    key, review = provider.save(db, p)
                    self.assertFalse(review.get("blocked"), review.get("blocked"))
                    backup = io.BytesIO()
                    portable.write_zip(db, key, backup)
                    self.assertEqual(portable.import_zip(dest, backup, key), key)
                    for i, report in enumerate(review["reports"]):
                        kinds.add(report["kind"])
                        rows = expected.pop(report["file"])
                        viewer = json.loads("".join(inspect(dest, key, import_review.provider(dest,key), i, export=True)))
                        self.assertEqual(list(comparable(r["values"] for r in viewer["records"])),
                                         list(comparable(rows)), report["file"])
                        fields = viewer["fields"]
                        self.assertEqual(len({f["id"] for f in fields}), max(map(len, rows)))
                        self.assertTrue(all(f["print"] is False for f in fields))
                    self.assertFalse(expected)
            self.assertEqual(kinds, set(required.split()) | {"Archive only"})
