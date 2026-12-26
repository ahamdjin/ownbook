"""Independent aging evidence against otherwise balanced QuickBooks histories."""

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
import qbo_aging as aging
import qbo_backup as b
from tests.test_qbo_backup import START, END, FILE, ENV, response
from tests.test_qbo_credits import CreditSource


def summary(role, entries):
    rows = []
    total = 0
    for uid, value in entries:
        rows.append(
            dict(
                ColData=[
                    dict(id=uid, value=uid),
                    dict(value=""),
                    dict(value=aging.money(value)),
                    dict(value=aging.money(value)),
                ]
            )
        )
        total += value
    rows.append(
        dict(
            type="Section",
            group="GrandTotal",
            Summary=dict(
                ColData=[
                    dict(value="TOTAL"),
                    dict(value=".00"),
                    dict(value=aging.money(total)),
                    dict(value=aging.money(total)),
                ]
            ),
        )
    )
    return dict(
        Header=dict(
            ReportName=aging.SIDES[role][0],
            EndPeriod=END,
            Currency="USD",
            Option=[dict(Name="report_date", Value=END)],
        ),
        Columns=dict(
            Column=[
                dict(ColType=role),
                *[
                    dict(ColType="Money", ColTitle=n)
                    for n in ("Current", "1 - 30", "Total")
                ],
            ]
        ),
        Rows=dict(Row=rows),
    )


def detail(role, entries):
    columns = [
        "open_bal",
        "cust_name" if role == "Customer" else "vend_name",
        "txn_type",
    ]
    rows = [
        dict(
            type="Data",
            ColData=[
                dict(value=aging.money(value)),
                dict(id=party),
                dict(id=uid, value=kind),
            ],
        )
        for uid, party, kind, value in entries
    ]
    return dict(
        Header=dict(ReportName=aging.SIDES[role][1], EndPeriod=END, Currency="USD"),
        Columns=dict(Column=[dict(ColType=k) for k in columns]),
        Rows=dict(Row=[dict(type="Section", Rows=dict(Row=rows))]),
    )


class AgingSource(CreditSource):
    def __init__(self):
        super().__init__()
        self.summaries = {
            "AgedReceivables": summary("Customer", [("A", 314999)]),
            "AgedPayables": summary("Vendor", [("V", 5000)]),
        }
        self.details = {
            "AgedReceivableDetail": detail(
                "Customer",
                [
                    ("10", "A", "Invoice", 140000),
                    ("11", "A", "Invoice", 178999),
                    ("15", "A", "Credit Memo", -4000),
                ],
            ),
            "AgedPayableDetail": detail(
                "Vendor",
                [("13", "V", "Bill", 7500), ("16", "V", "Vendor Credit", -2500)],
            ),
        }

    def __call__(self, path, params, accept="application/json"):
        name = path.split("/")[-1]
        if name in aging.REPORTS:
            assert params["report_date"] == END and "start_date" not in params
            assert params == (
                {"report_date": END, "accounting_method": "Accrual"}
                if name == "AgedPayableDetail"
                else {"report_date": END, "aging_method": "Report_Date"}
            )
            return response({**self.summaries, **self.details}[name])
        return super().__call__(path, params, accept)


class Aging(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.source = AgingSource()
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "connection", return_value=self.source))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))

    def capture(self):
        return b.backup(self.db, "123", "sandbox", START, END, self.root / "none")[0]

    def test_reopened_and_exported_with_credits(self):
        key = self.capture()
        result = import_review.verify_workspace(self.db, key, self.root)["aging"]
        for role, expected, count in (
            ("Customer", "3149.99", 3),
            ("Vendor", "50.00", 2),
        ):
            self.assertEqual(result[role]["net"], expected)
            self.assertEqual(result[role]["summary"]["reported"], expected)
            self.assertEqual(
                result[role]["detail"], dict(state="matched", documents=count)
            )
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            self.assertEqual(
                json.loads(z.read("receipt.json"))["workspaceVerification"]["aging"],
                result,
            )

    def test_party_swap_same_total_blocks(self):
        self.source.summaries["AgedPayables"] = summary(
            "Vendor", [("V", 4999), ("Other", 1)]
        )
        key = self.capture()
        with self.assertRaisesRegex(ValueError, "Vendor aging summary"):
            import_review.verify_workspace(self.db, key, self.root)
        self.assertIsNone(import_review.checked_receipt(self.db, key))
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            receipt = json.loads(z.read("receipt.json"))
        self.assertNotIn("workspaceVerification", receipt)
        self.assertEqual(
            receipt["agingConflict"]["Vendor"]["summary"]["rows"],
            [
                dict(id="Other", local="0.00", reported="0.01"),
                dict(id="V", local="50.00", reported="49.99"),
            ],
        )

    def test_missing_invoice_and_balanced_total(self):
        self.source.details["AgedReceivableDetail"] = detail(
            "Customer",
            [("10", "A", "Invoice", 318999), ("15", "A", "Credit Memo", -4000)],
        )
        with self.assertRaisesRegex(ValueError, "transaction ID 10, 11"):
            import_review.verify_workspace(self.db, self.capture(), self.root)

    def test_limitations_are_explicit(self):
        self.source.summaries["AgedPayables"]["Header"]["EndPeriod"] = "2025-10-31"
        self.source.summaries["AgedReceivables"]["Header"]["Customer"] = "A"
        del self.source.details["AgedReceivableDetail"]["Columns"]
        self.source.details["AgedPayableDetail"]["Columns"]["Column"][0]["ColType"] = (
            "amount"
        )
        result = import_review.verify_workspace(self.db, self.capture(), self.root)[
            "aging"
        ]
        self.assertEqual(result["Customer"]["summary"]["state"], "unchecked")
        self.assertEqual(result["Customer"]["detail"]["state"], "unchecked")
        self.assertEqual(result["Vendor"]["summary"]["state"], "unchecked")
        self.assertEqual(result["Vendor"]["detail"]["state"], "ids-only")

    def test_explicit_empty_report_must_agree(self):
        report = self.source.summaries["AgedPayables"]
        report["Header"]["Option"].append(dict(Name="NoReportData", Value="true"))
        report["Rows"] = {}
        with self.assertRaisesRegex(ValueError, "Vendor aging summary"):
            import_review.verify_workspace(self.db, self.capture(), self.root)

    def test_invalid_bucket_totals_block(self):
        self.source.summaries["AgedReceivables"]["Rows"]["Row"][0]["ColData"][1][
            "value"
        ] = "1.00"
        with self.assertRaisesRegex(ValueError, "periods disagree"):
            import_review.verify_workspace(self.db, self.capture(), self.root)
