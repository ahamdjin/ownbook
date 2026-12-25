"""Full-history file imports must not lose offsetting postings or contact rows."""

import json
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import archive
import qbo_migration

from . import crosscheck, grouped, save
from .reader import amount
from .test_files import upload

LEDGER = (
    "Date,Transaction Type,Account,Debit,Credit\n"
    "2026-12-01,Deposit,Checking,75,\n"
    "2026-12-01,Deposit,Total Revenue,,75\n"
    "2026-12-02,Journal Entry,Checking,.25,\n"
    "2026-12-02,Journal Entry,Total Revenue,,.25\n"
    "2026-12-03,Journal Entry,Checking,,.25\n"
    "2026-12-03,Journal Entry,Total Revenue,.25,\n"
)


class ReportChecks(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(folder / "db")))

    def save_ledger(self, ledger):
        return save(
            self.db,
            dict(
                company="Report demo",
                companyId="100",
                companyType="sandbox",
                confirmed=True,
                **{"from": "2026-01-01", "through": "2026-12-31"},
                files=[
                    upload("Journal.csv", ("Journal\n" + LEDGER).encode()),
                    upload(
                        "Account List.csv",
                        b"Account,Type\nChecking,Bank\nTotal Revenue,Income\n",
                    ),
                    upload(
                        "Customers.csv",
                        b"Customer,Email\nTotal Office Supply,office@example.test\n",
                    ),
                    upload("General Ledger.csv", ledger.encode()),
                ],
            ),
        )

    def test_original_and_equal_net_errors(self):
        good, review = self.save_ledger(LEDGER)
        self.assertNotIn("blocked", review)
        self.assertEqual(review["transactions"], 3)
        _, raw = qbo_migration.convert(self.db, good)
        self.assertEqual(json.loads(raw)["lines"], 6)
        self.assertEqual(amount("-.25"), -25)
        for ledger in [
            "\n".join(LEDGER.splitlines()[:3]),
            LEDGER.replace("12-02", "12-04"),
            LEDGER.replace(".25", ".28"),
            LEDGER + "\n".join(LEDGER.splitlines()[3:]),
        ]:
            with self.subTest(ledger=ledger):
                key, review = self.save_ledger(ledger)
                self.assertIn("General Ledger disagrees", review["blocked"])
                with self.assertRaises(ValueError):
                    qbo_migration.convert(self.db, key)
        self.assertEqual(self.save_ledger(LEDGER)[0], good)
        self.assertEqual(qbo_migration.convert(self.db, good)[1], raw)

    def test_customer_name_is_not_a_subtotal(self):
        from .normalize import directory

        groups, _ = grouped(
            [
                (
                    "Customers.csv",
                    b"Customer,Email\nTotal Office Supply,office@example.test\n",
                )
            ],
            {},
        )
        customers = directory(groups)[0]["Customer"]
        self.assertEqual(
            [r["DisplayName"] for r in customers.values()], ["Total Office Supply"]
        )

    def test_two_sided_row_and_nonzero_opening_fail(self):
        for bad in [
            LEDGER.replace("Checking,75,", "Checking,80,5"),
            LEDGER + "Beginning Balance,,Checking,1,\n",
        ]:
            self.assertIn("blocked", self.save_ledger(bad)[1])

    def test_no_invented_zero_rows_in_connected_checks(self):
        groups, _ = grouped(
            [("Journal.csv", (LEDGER + "2026-12-05,Payment,Checking,.00,\n").encode())],
            {},
        )
        controls = {
            "qbo": {"roles": {}},
            "movement": {},
            "from": "2026-01-01",
            "through": "2026-12-31",
        }
        with self.assertRaisesRegex(ValueError, "zero-value"):
            crosscheck(groups, controls, [], Counter())

    def test_details_for_identical_money_and_date(self):
        from .test_files import ROOT, fixture

        ledger = (ROOT / "journal.csv").read_bytes()
        payload = fixture()
        for old, new in [
            (b"T102", b"T103"),
            (b"Invoice", b"Bill"),
            (b"Juniper Studio", b"Different customer"),
            (b"INV-1042", b"INV-1043"),
        ]:
            with self.subTest(field=old):
                key, review = save(
                    self.db,
                    dict(
                        payload,
                        files=payload["files"]
                        + [upload("General Ledger.csv", ledger.replace(old, new, 1))],
                    ),
                )
                self.assertIn("document number", review["blocked"])
                with self.assertRaises(ValueError):
                    qbo_migration.convert(self.db, key)
        key, review = save(
            self.db,
            dict(
                payload, files=payload["files"] + [upload("General Ledger.csv", ledger)]
            ),
        )
        self.assertNotIn("blocked", review)
        qbo_migration.convert(self.db, key)

    def test_equal_postings_must_match_distinct_documents(self):
        rows = [
            (2, "A", "2026-01-04", "Invoice", "INV1", "Store", "", "AR", 1000, 0),
            (3, "B", "2026-01-04", "Invoice", "INV2", "Other", "", "AR", 1000, 0),
        ]
        controls = {
            "qbo": {"roles": {"AR": "RECEIVABLE"}},
            "movement": {"AR": "20.00"},
            "from": "2026-01-01",
            "through": "2026-12-31",
        }
        entities = {
            "Invoice": {"A": {"CustomerRef": {"value": "1"}}},
            "Customer": {"1": {"FullyQualifiedName": "Parent:Store"}},
        }

        def check(name, first, second):
            raw = f"Date,Transaction Type,Transaction ID,Num,Name,Account,Debit,Credit\n2026-01-04,Invoice,{first},AR,10,\n2026-01-04,Invoice,{second},AR,10,\n"
            groups, _ = grouped([(name, raw.encode())], {})
            crosscheck(groups, controls, iter(rows), Counter(), entities=entities)

        for title in ("Journal.csv", "General Ledger.csv"):
            check(title, ",,", "A,INV1,Parent:Store")
            check(title, "B,INV2,Other", "A,INV1,Store")
            for bad in (
                "B,INV1,Store",
                "A,INV2,Store",
                "A,INV1,Elsewhere:Store",
                "B,INV2,Other",
            ):
                with (
                    self.subTest(title=title, bad=bad),
                    self.assertRaisesRegex(ValueError, "document number"),
                ):
                    check(title, "B,INV2,Other", bad)

    def test_subcustomer_alias_must_belong_to_the_correct_parent(self):
        from .open_items import check

        entities = {
            "Invoice": {
                "A": {
                    "Balance": "15",
                    "TxnDate": "2026-01-01",
                    "CustomerRef": {"value": "1"},
                }
            },
            "Customer": {
                "1": {"DisplayName": "Store", "FullyQualifiedName": "Parent:Store"}
            },
        }
        for party in ("Store", "Parent:Store", "Wrong parent:Store"):
            report, _ = grouped(
                [
                    (
                        "Open Invoices.csv",
                        f"Date,Customer,Open Balance\n2026-01-01,{party},15\n".encode(),
                    )
                ],
                {"openReports": True},
            )
            if party.startswith("Wrong"):
                with self.assertRaisesRegex(ValueError, "unique"):
                    check(report, entities, "2026-01-31")
            else:
                self.assertEqual(
                    check(report, entities, "2026-01-31")["OpenInvoices"]["cents"], 1500
                )

    def test_continuation_rows_and_totals_in_date_column(self):
        from .normalize import normalize

        period = {"from": "2026-01-01", "through": "2026-12-31"}

        def convert(detail):
            raw = (
                "Date,Transaction Type,Account,Debit,Credit\n"
                + detail
                + "TOTAL,,,75,75\n"
            )
            groups, _ = grouped(
                [
                    ("Journal.csv", raw.encode()),
                    ("General Ledger.csv", LEDGER.split("2026-12-02")[0].encode()),
                    (
                        "Account List.csv",
                        b"Account,Type\nChecking,Bank\nTotal Revenue,Income\n",
                    ),
                ],
                period,
            )
            return normalize(groups, period)

        good = "2026-12-01,Deposit,Checking,75,\n0-00-00,,Total Revenue,,75\n"
        self.assertEqual(len(convert(good)[1]), 2)
        for bad in [
            good.replace("2026-12-01", "0-00-00"),
            good.replace("0-00-00,,", "0-00-00,Deposit,"),
            good + "0-00-00,,Checking,75,\n",
        ]:
            with self.assertRaisesRegex(ValueError, "continuation"):
                convert(bad)
