"""Synthetic Intuit responses only. requests_mock rejects all unmatched calls."""

import json
import os
import sqlite3
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import requests_mock

import archive
import book
import connectors as c
import qbo_migration as q
from tests.test_archive import C, J

URL = "https://sandbox-quickbooks.api.intuit.com/v3/company/123/"
START = "2026-01-01"
END = "2026-12-31"
ACCOUNTS = [
    ("1", "Checking", "Bank"),
    ("2", "AR", "Accounts Receivable"),
    ("3", "Design", "Income"),
    ("4", "AP", "Accounts Payable"),
    ("5", "Materials", "Expense"),
    ("6", "Freight", "Expense"),
]


def link(kind, uid, value):
    return {"Amount": value, "LinkedTxn": [{"TxnType": kind, "TxnId": uid}]}


def fixture():
    day = "2026-02-02"

    def doc(uid, amount, **kwargs):
        return dict(Id=uid, TxnDate=day, TotalAmt=amount, **kwargs)

    customer = {"value": "A"}
    vendor = {"value": "V"}
    rows = {
        "Account": [{"Id": i, "Name": n, "AccountType": t} for i, n, t in ACCOUNTS],
        "Customer": [
            {"Id": "A", "DisplayName": "Juniper"},
            {"Id": "B", "DisplayName": "Willow", "Active": False},
        ],
        "Vendor": [{"Id": "V", "DisplayName": "Office"}],
        "Invoice": [
            doc(
                "10",
                4500,
                CustomerRef=customer,
                DocNumber="I1",
                Balance=1500,
                LinkedTxn=[{"TxnType": "Payment", "TxnId": "12"}],
            ),
            doc(
                "11",
                2350,
                CustomerRef=customer,
                DocNumber="I2",
                Balance=1849.99,
                LinkedTxn=[{"TxnType": "Payment", "TxnId": "12"}],
            ),
        ],
        "Payment": [
            doc(
                "12",
                3500.01,
                CustomerRef=customer,
                PaymentRefNum="P1",
                UnappliedAmt=0,
                Line=[link("Invoice", "10", 3000), link("Invoice", "11", 500.01)],
            )
        ],
        "Bill": [
            doc(
                "13",
                950,
                VendorRef=vendor,
                DocNumber="B1",
                Balance=150,
                LinkedTxn=[{"TxnType": "BillPaymentCheck", "TxnId": "14"}],
            )
        ],
        "BillPayment": [
            doc(
                "14",
                800,
                VendorRef=vendor,
                DocNumber="BP",
                Line=[link("Bill", "13", 800)],
            )
        ],
    }
    headers = [
        "tx_date",
        "txn_type",
        "doc_num",
        "name",
        "account_name",
        "debt_amt",
        "credit_amt",
        "memo",
    ]
    cols = {"Column": [{"MetaData": [{"Name": "ColKey", "Value": h}]} for h in headers]}
    entries = []

    def add(uid, kind, ref, who, amounts):
        for account, value in amounts:
            cells = [
                {"value": day},
                {"value": kind, "id": uid},
                {"value": ref},
                {"value": "Customer", "id": who},
                {"value": "account", "id": account},
                {"value": str(max(0, value))},
                {"value": str(max(0, -value))},
                {"value": ""},
            ]
            entries.append({"type": "Data", "ColData": cells})

    add("10", "Invoice", "I1", "A", [("2", 4500), ("3", -4500)])
    add("11", "Invoice", "I2", "A", [("2", 2350), ("3", -2350)])
    add("12", "Payment", "P1", "A", [("1", 3500.01), ("2", -3500.01)])
    add("13", "Bill", "B1", "V", [("4", -950), ("5", 900), ("6", 50)])
    add("14", "Bill Payment (Check)", "BP", "V", [("1", -800), ("4", 800)])
    reports = {}
    for name in ("JournalReport", "GeneralLedger"):
        header = {
            "ReportName": name,
            "ReportBasis": "Accrual",
            "Currency": "USD",
            "StartPeriod": START,
            "EndPeriod": END,
        }
        reports[name] = {
            "Header": header,
            "Columns": cols,
            "Rows": {"Row": json.loads(json.dumps(entries))},
        }
    return rows, reports


def capture(folder, rows, reports, token_path, fail=None):
    from quickbooks.settings import INTUIT_TOKEN_URL

    def query(req, context):
        sql = parse_qs(urlparse(req.url).query)["query"][0]
        name = sql.split()[3]
        if name in q.LISTS:
            assert "Active IN (true, false)" in sql
        start = int(sql.split("STARTPOSITION ")[1].split()[0])
        if fail and fail == (name, start):
            context.status_code = 403
            return {}
        page = rows.get(name, [])[start - 1 : start + 999]
        return {
            "QueryResponse": {
                name: page,
                "startPosition": start,
                "maxResults": len(page),
            }
        }

    with (
        requests_mock.Mocker() as m,
        patch.dict(
            os.environ,
            {
                "QBO_CLIENT_ID": "fake",
                "QBO_CLIENT_SECRET": "fake",
                "QBO_REFRESH_TOKEN": "fake",
            },
        ),
    ):
        m.post(
            INTUIT_TOKEN_URL,
            json={"access_token": "test", "refresh_token": "test", "expires_in": 3600},
        )
        m.get(
            URL + "companyinfo/123", json={"CompanyInfo": {"CompanyName": "Northline"}}
        )
        m.get(URL + "query", json=query)
        for name, report in reports.items():
            m.get(URL + "reports/" + name, json=report)
        if folder is None:
            c.main()
        else:
            q.export(folder, "123", token_path, "sandbox", START, END)
        assert all(
            r.method == "GET" or r.url == INTUIT_TOKEN_URL for r in m.request_history
        )


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "result.sqlite"
        self.db = archive.connect(self.root / "archive.sqlite")
        self.addCleanup(self.db.close)
        self.rows, self.reports = fixture()

    def capture(self, fail=None):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        capture(folder, self.rows, self.reports, self.root / "mock-token", fail)
        self.folder = folder
        return c.store(self.db, c.QBO, folder)

    def test_full_chain_replay_and_restore(self):
        key = self.capture()
        self.assertEqual(key, self.capture())
        report = q.migrate(self.db, key, self.path)
        self.assertEqual(
            (report["journals"], report["allocations"], report["debits_usd"]),
            (5, 3, "12100.01"),
        )
        self.assertTrue(report["beancount_checked"])
        before = self.path.read_bytes()
        self.assertEqual(report, q.migrate(self.db, key, self.path))
        self.assertEqual(before, self.path.read_bytes())
        with book.readonly(self.path) as db:
            self.assertEqual(
                db.execute(
                    "select txn,remaining_cents from source_documents order by txn"
                ).fetchall(),
                [("10", 150000), ("11", 184999), ("12", 0), ("13", 15000), ("14", 0)],
            )
            self.assertEqual(
                db.execute(
                    "select * from payment_allocations order by target"
                ).fetchall(),
                [("12", "10", 300000), ("12", "11", 50001), ("14", "13", 80000)],
            )
        dest = self.root / "recovered"
        c.restore(self.db, key, dest)
        self.assertEqual(
            {p.name: p.read_bytes() for p in self.folder.iterdir()},
            {p.name: p.read_bytes() for p in dest.iterdir()},
        )
        with self.assertRaises(FileExistsError):
            c.restore(self.db, key, dest)
        self.assertEqual(
            self.db.execute("select count(*) from sources").fetchone()[0], 1
        )

    def test_missing_artifact(self):
        key = self.capture()
        self.db.execute("DELETE FROM artifacts WHERE file='payment.jsonl'")
        self.db.commit()
        dest = self.root / "recovered"
        for operation in [
            lambda: c.restore(self.db, key, dest),
            lambda: q.migrate(self.db, key, self.path),
            lambda: c.store(self.db, c.QBO, self.folder),
        ]:
            with self.assertRaisesRegex(ValueError, "inventory"):
                operation()
        self.assertFalse(dest.exists())
        self.assertFalse(self.path.exists())

    def test_tampered_payload(self):
        key = self.capture()
        self.db.execute("UPDATE artifacts SET payload=x'00' WHERE file='source.json'")
        dest = self.root / "recovered"
        with self.assertRaisesRegex(ValueError, "Damaged artifact"):
            c.restore(self.db, key, dest)
        self.assertFalse(dest.exists())

    def test_csv_wrong_customer_and_reference(self):
        for bad in [
            J.replace(b"Juniper Studio,Partial", b"Willow Partners,Partial"),
            J.replace(b"Partial payment INV-1042", b"Partial payment INV-1043"),
        ]:
            with self.assertRaisesRegex(ValueError, "Quarantined"):
                archive.ingest(self.db, "journal-v1", bad, C)

    def test_failures(self):
        for flaw, match in [
            ("party", "party"),
            ("same_party_wrong_invoice", "balance"),
            ("unlinked", "links disagree"),
            ("duplicate", "duplicate"),
            ("vendor", "Vendor"),
            ("extra_cent", "allocations"),
            ("missing", "out-of-period"),
            ("gl", "disagree"),
            ("date", "date"),
            ("basis", "basis"),
            ("currency", "currency"),
            ("report_party", "party"),
            ("ref", "reference"),
            ("missing_txn", "unsupported"),
            ("wrong_report_account", "disagree"),
            ("missing_gl", "disagree"),
        ]:
            with self.subTest(flaw=flaw):
                self.rows, self.reports = fixture()
                payment = self.rows["Payment"][0]
                journal = self.reports["JournalReport"]["Rows"]["Row"]
                if flaw == "party":
                    payment["CustomerRef"] = {"value": "B"}
                if flaw == "same_party_wrong_invoice":
                    payment["Line"].reverse()
                    payment["Line"][0]["Amount"] = 3000
                    payment["Line"][1]["Amount"] = 500.01
                if flaw == "unlinked":
                    self.rows["Invoice"][0]["LinkedTxn"] = []
                if flaw == "duplicate":
                    payment["Line"].append(payment["Line"][0])
                if flaw == "vendor":
                    self.rows["BillPayment"][0]["VendorRef"] = {"value": "X"}
                if flaw == "extra_cent":
                    payment["Line"][1]["Amount"] = 500.02
                if flaw == "missing":
                    payment["Line"][1]["LinkedTxn"][0]["TxnId"] = "999"
                if flaw == "gl":
                    self.reports["GeneralLedger"]["Rows"]["Row"][0]["ColData"][5][
                        "value"
                    ] = "4500.01"
                if flaw == "date":
                    self.reports["GeneralLedger"]["Header"]["StartPeriod"] = (
                        "2025-01-01"
                    )
                if flaw == "basis":
                    self.reports["JournalReport"]["Header"]["ReportBasis"] = "Cash"
                if flaw == "currency":
                    payment["CurrencyRef"] = {"value": "CAD"}
                if flaw == "report_party":
                    journal[4]["ColData"][3]["id"] = "B"
                if flaw == "ref":
                    journal[0]["ColData"][2]["value"] = "I2"
                if flaw == "missing_txn":
                    self.rows["Invoice"].pop()
                if flaw == "wrong_report_account":
                    journal[0]["ColData"][4]["id"] = "1"
                if flaw == "missing_gl":
                    self.reports["GeneralLedger"]["Rows"]["Row"].pop()
                with self.assertRaisesRegex(ValueError, match):
                    q.migrate(self.db, self.capture(), self.path)
                self.assertFalse(self.path.exists())

    def test_nested_ledger_partial_unapplied_and_sparse_journal(self):
        p = self.rows["Payment"][0]
        p.update(UnappliedAmt=100, TotalAmt=3600.01)
        for report in self.reports.values():
            data = report["Rows"]["Row"]
            data[4]["ColData"][5]["value"] = "3600.01"
            data[5]["ColData"][6]["value"] = "3600.01"
        data = self.reports["JournalReport"]["Rows"]["Row"]
        data[1]["ColData"][:4] = [{"value": ""}] * 4
        gl = self.reports["GeneralLedger"]
        sections = defaultdict(list)
        for row in gl["Rows"]["Row"]:
            account = row["ColData"][4].pop("id")
            sections[account].append(row)
        gl["Rows"]["Row"] = [
            {
                "type": "Section",
                "Header": {"ColData": [{"id": a}]},
                "Rows": {"Row": rs},
                "Summary": {"ColData": [{"value": "Total"}]},
            }
            for a, rs in sections.items()
        ]
        key = self.capture()
        q.migrate(self.db, key, self.path)
        with book.readonly(self.path) as db:
            self.assertEqual(
                db.execute(
                    "select remaining_cents from source_documents where txn='12'"
                ).fetchone(),
                (10000,),
            )

    def test_saved_link_tamper_and_missing_original(self):
        key = self.capture()
        report = q.migrate(self.db, key, self.path)
        db = sqlite3.connect(self.path)
        with db:
            db.execute(
                "update payment_allocations set amount_cents=amount_cents+1 where target='11'"
            )
        db.close()
        with self.assertRaisesRegex(ValueError, "differs from source"):
            q.migrate(self.db, key, self.path)
        self.db.execute("DELETE FROM artifacts WHERE file='payment.jsonl'")
        with self.assertRaisesRegex(ValueError, "inventory"):
            archive.read(self.db, report["snapshot"])

    def test_multipage(self):
        big_fixture(self.rows, self.reports)
        import requests

        with self.assertRaises(requests.HTTPError):
            self.capture(("Invoice", 1001))
        self.assertEqual(
            self.db.execute("select count(*) from sources").fetchone(), (0,)
        )
        self.assertFalse(self.path.exists())
        key = self.capture()
        self.assertEqual(
            self.db.execute(
                "select records from artifacts where file='invoice.jsonl'"
            ).fetchone(),
            (1001,),
        )
        report = q.migrate(self.db, key, self.path)
        self.assertEqual(report["journals"], 1004)
        self.assertEqual(report["documents"], 1004)
        self.assertEqual(report["allocations"], 3)
        self.assertEqual(report["debits_usd"], "12110.00")

    def test_legacy_capture_refused(self):
        folder = self.root / "legacy"
        folder.mkdir()
        (folder / "source.json").write_text('{"realm":"123","environment":"sandbox"}')
        (folder / "invoice.jsonl").write_text('{"Id":"1"}\n')
        with self.assertRaisesRegex(ValueError, "lacks reports"):
            q.migrate(self.db, c.store(self.db, c.QBO, folder), self.path)
        self.assertFalse(self.path.exists())

    def test_one_command(self):
        import io
        import sys
        from contextlib import redirect_stderr, redirect_stdout

        stream = io.StringIO()
        with (
            patch.object(
                sys,
                "argv",
                [
                    "connectors.py",
                    "--database",
                    str(self.root / "direct.sqlite"),
                    "qbo",
                    "123",
                    "--from",
                    START,
                    "--through",
                    END,
                    "--book",
                    str(self.path),
                ],
            ),
            redirect_stdout(stream),
            redirect_stderr(io.StringIO()),
        ):
            capture(None, self.rows, self.reports, None)
        result = json.loads(stream.getvalue())
        self.assertEqual(result["open_invoices_usd"], "3349.99")
        self.assertEqual(result["open_bills_usd"], "150.00")
        self.assertEqual(result["unapplied_payments_usd"], "0.00")
        self.assertEqual(result["environment"], "sandbox")
        self.assertTrue(self.path.exists())

    def test_changed_capture_does_not_replace_previous_book(self):
        key = self.capture()
        q.migrate(self.db, key, self.path)
        before = self.path.read_bytes()
        self.rows["Customer"][0]["DisplayName"] = "Renamed"
        updated = self.capture()
        self.assertNotEqual(key, updated)
        with self.assertRaisesRegex(ValueError, "different snapshot"):
            q.migrate(self.db, updated, self.path)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(
            q.migrate(self.db, updated, self.root / "new.sqlite")["documents"], 5
        )

    def test_no_false_positive_on_previous_csv_without_links(self):
        controls = json.loads(C)
        controls.pop("documents")
        key = archive.ingest(self.db, "journal-v1", J, json.dumps(controls).encode())
        roles = json.loads((archive.ROOT / "examples/accounts.json").read_text())
        with self.assertRaisesRegex(ValueError, "evidence required"):
            book.build(self.db, key, roles, self.path, True)
        self.assertFalse(self.path.exists())

    def test_controlled_journal_entry(self):
        self.rows["JournalEntry"] = [
            {"Id": "22", "TxnDate": "2026-02-02", "DocNumber": "JE-22"}
        ]
        from copy import deepcopy

        for report in self.reports.values():
            items = report["Rows"]["Row"]
            for row in deepcopy(items[:2]):
                cells = row["ColData"]
                cells[1] = {"value": "Journal Entry", "id": "22"}
                cells[2] = {"value": "JE-22"}
                cells[3] = {"value": ""}
                cells[4]["id"] = "1" if cells[4]["id"] == "2" else "3"
                items.append(row)
        report = q.migrate(self.db, self.capture(), self.path)
        self.assertEqual(report["journals"], 6)
        self.assertEqual(report["debits_usd"], "16600.01")

    def test_explicit_cli(self):
        import subprocess
        import sys

        key = self.capture()
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(archive.ROOT / "connectors.py"),
                "--database",
                str(self.root / "archive.sqlite"),
                "qbo-migrate",
                key,
                str(self.path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(result.stdout)["allocations"], 3)


def big_fixture(rows, reports):
    from copy import deepcopy

    for i in range(999):
        uid = str(i + 100)
        rows["Invoice"].append(
            {
                "Id": uid,
                "TxnDate": "2026-02-02",
                "CustomerRef": {"value": "B"},
                "TotalAmt": 0.01,
                "Balance": 0.01,
                "DocNumber": "ref-" + uid,
            }
        )
        for report in reports.values():
            items = report["Rows"]["Row"]
            for row in deepcopy(items[:2]):
                cells = row["ColData"]
                cells[1]["id"] = uid
                cells[2]["value"] = "ref-" + uid
                cells[3]["id"] = "B"
                for cell in cells[5:7]:
                    if cell["value"] != "0":
                        cell["value"] = "0.01"
                items.append(row)
