"""Small synthetic examples of the two layouts in Intuit's bulk and report exports."""

from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from openpyxl import Workbook

from .excel import report_amount
from .normalize import journal_rows, total
from .reader import classify, tables


def report(formula="=1201.00"):
    source, result = BytesIO(), BytesIO()
    book = Workbook()
    sheet = book.active
    sheet.title = "Trial Balance"
    sheet.append(["Trial Balance"])
    sheet.append([None, "Debit", "Credit"])
    sheet.append(["Checking", formula])
    sheet.append(["Service revenue", None, "=1201.00"])
    sheet.append(["TOTAL", "=(B3)+(B4)", "=(C3)+(C4)"])
    sheet.append(["Friday, Dec 18, 2026 11:08:35 AM GMT-8 - Accrual Basis"])
    book.save(source)
    with ZipFile(source) as z, ZipFile(result, "w") as out:
        for name in z.namelist():
            raw = z.read(name)
            if name.endswith("sheet1.xml"):
                for empty in (b"<v></v>", b"<v/>", b"<v />"):
                    raw = raw.replace(empty, b"<v>0.0</v>")
            out.writestr(name, raw)
    return result.getvalue()


class ExcelExport(TestCase):
    def test_zero_cache(self):
        [(name, data)] = tables([("Trial_balance.xlsx", report())])
        kind, rows = classify(name, data)
        self.assertEqual(kind, "TrialBalance")
        self.assertEqual(rows[0]["debit"], "1201.00")
        self.assertEqual(rows[1]["credit"], "1201.00")
        self.assertEqual(rows[2]["credit"], "1201.00")
        self.assertTrue(total(rows[-1]))
        self.assertFalse(total(dict(rows[-1], debit="4")))
        self.assertEqual(report_amount("(0)-(-0.12)", "B", 1, []), 12)

    def test_unknown_expressions_do_not_become_zero(self):
        for formula in ("=B3", "=C2", "=SUM(B1:B2)", "=1*2", "=A!B2", "=(1", "=1+"):
            with self.subTest(formula=formula), self.assertRaises(ValueError):
                list(tables([("Trial_balance.xlsx", report(formula))]))

    def test_journal_subtotal(self):
        data = [
            ["", "Date", "Transaction Type", "Account", "Debit", "Credit"],
            ["", "07/07/2026", "Deposit", "Checking", "5000", ""],
            ["", "", "", "Opening Balance Equity", "", "5000"],
            ["", "", "", "", "5000", "5000"],
            ["Friday, December 18, 2026 07:11 PM GMTZ"],
        ]
        _, rows = classify("Journal.xlsx", data)
        self.assertEqual([total(r) for r in journal_rows(rows)], [False, False, True, True])
        rows[2]["credit"] = "5000.01"
        with self.assertRaisesRegex(ValueError, "subtotal"):
            list(journal_rows(rows))
