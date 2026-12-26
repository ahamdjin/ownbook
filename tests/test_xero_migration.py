"""Offline XeroTrust source, ZIP restore, verified working book and payments."""

import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import archive
import connectors
import import_review
import portable
from tests.test_qbo_backup import server, api, crm


def fixture():
    def journal(num, source, typ, debit, credit, value):
        return dict(
            JournalNumber=num,
            JournalID=f"j{num}",
            SourceID=source,
            SourceType=typ,
            JournalDate="2026-01-02T00:00:00",
            JournalLines=[
                dict(AccountID=debit, NetAmount=value),
                dict(AccountID=credit, NetAmount=-value),
            ],
        )

    def invoice(uid, typ, number, total, due):
        return dict(
            InvoiceID=uid,
            InvoiceNumber=number,
            Type=typ,
            Status="AUTHORISED",
            Date="2026-01-02",
            DueDate="2026-01-15",
            Contact=dict(ContactID="party"),
            CurrencyCode="USD",
            Total=total,
            AmountDue=due,
        )

    return {
        "organisations": [
            dict(OrganisationID="demo", BaseCurrency="USD", Name="Offline Xero demo")
        ],
        "contacts": [
            dict(
                ContactID="party", Name="Maple studio", IsSupplier=True, IsCustomer=True
            )
        ],
        "accounts": [
            dict(AccountID=k, Code=k, Type=t, SystemAccount=z, Name=n)
            for k, t, z, n in [
                ("cash", "BANK", "", "Checking"),
                ("ar", "CURRENT", "DEBTORS", "Receivables"),
                ("ap", "CURRLIAB", "CREDITORS", "Payables"),
                ("sales", "REVENUE", "", "Services"),
                ("fees", "EXPENSE", "", "Fees"),
                ("capital", "EQUITY", "", "Capital"),
            ]
        ],
        "items": [
            dict(
                ItemID="sku",
                Name="Consultation",
                SalesDetails=dict(AccountCode="sales", UnitPrice=125),
            )
        ],
        "journals-2026-01": [
            journal(1, "start", "MANJOURNAL", "cash", "capital", 200),
            journal(2, "inv", "ACCREC", "ar", "sales", 125),
            journal(3, "bill", "ACCPAY", "fees", "ap", 55),
            journal(4, "p", "ACCRECPAYMENT", "cash", "ar", 25),
        ],
        "invoices": [
            invoice("inv", "ACCREC", "INV-102", 125, 100),
            invoice("bill", "ACCPAY", "B-100", 55, 55),
        ],
        "payments": [
            dict(
                PaymentID="p",
                Status="AUTHORISED",
                PaymentType="ACCRECPAYMENT",
                Invoice=dict(InvoiceID="inv"),
                Date="2026-01-02",
                Amount=25,
            )
        ],
    }


def store(db, folder, rows):
    folder.mkdir()
    (folder / "tenant.json").write_text(
        json.dumps(dict(tenantId="demo", tenantName="Offline Xero demo"))
    )
    for kind, group in rows.items():
        (folder / (kind + ".jsonl")).write_text(
            "".join(json.dumps(r) + "\n" for r in group)
        )
    return connectors.store(db, connectors.XERO, folder)


class XeroMigration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(crm, "KEY", self.root / "offline.key"))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "original.sqlite"))
        )

    def test_integrity(self):
        for i in range(5):
            rows = fixture()
            if i == 0:
                rows["invoices"][0]["AmountDue"] = 99
            if i == 1:
                rows["organisations"][0]["BaseCurrency"] = "NZD"
            if i == 2:
                rows["journals-2026-01"][0]["JournalNumber"] = 9
            if i == 3:
                rows["journals-2026-01"][2]["JournalLines"][0]["NetAmount"] = 54
            if i == 4:
                rows["payments"][0]["Invoice"]["InvoiceID"] = "bill"
            key = store(self.db, self.root / str(i), rows)
            with self.assertRaises(ValueError):
                import_review.verify_workspace(self.db, key, self.root)
            self.assertFalse(
                self.db.execute("SELECT 1 FROM workspace_checks").fetchall()
            )

    def test_reopen(self):
        key = store(self.db, self.root / "tenant", fixture())
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        folder = self.root / "dest"
        dest = folder / "imports"
        dest.mkdir(parents=True)
        with closing(archive.connect(dest / "archive.sqlite")) as db:
            self.assertEqual(portable.import_zip(db, stream, key), key)
        with server.serve(folder) as port:
            setup = api.issue(folder, "setup", "provision")

            def catalog():
                return server.http(port, setup, "/imports/catalog")[0]

            row = catalog()
            self.assertTrue(row["canVerify"])
            self.assertFalse(row["source"])
            result = server.http(port, setup, "/imports/verify/" + row["id"], {})
            self.assertTrue(result["workingBookVerified"])
            self.assertNotIn("workforce", result)
            self.assertFalse(result["trialVerified"])
            source = catalog()["source"]
            self.assertTrue(source)
            uid = server.http(
                port, setup, "/books", dict(name="Restored", source=source)
            )["id"]
            self.assertEqual(catalog()["workspaces"], [dict(id=uid, name="Restored", exact=True)])
            newer = fixture()
            newer["contacts"][0]["Name"] = "Updated contact"
            with closing(archive.connect(dest / "archive.sqlite")) as db:
                store(db, self.root / "newer", newer)
            second = next(x for x in server.http(port, setup, "/imports/catalog") if x["id"] != row["id"])
            server.http(port, setup, "/imports/verify/" + second["id"], {})
            second = next(x for x in server.http(port, setup, "/imports/catalog") if x["id"] == second["id"])
            self.assertEqual(second["workspaces"], [dict(id=uid, name="Restored", exact=False)])
            writer = api.issue(folder, uid, "write")
            base = "/books/" + uid
        with server.serve(folder) as port:
            for number, route, value in (
                ("inv", "receipts", "100"),
                ("bill", "bill-payments", "55"),
            ):
                state = server.http(port, writer, base)
                self.assertEqual(len(state["products"]), 1)
                bank = next(a["id"] for a in state["accounts"] if a["role"] == "BANK")
                d = next(a for a in state["acts"] if a["num"] == number)
                self.assertEqual(d["balance"], int(value) * 100)
                body = dict(
                    request="settle-" + number,
                    version=state["company"]["version"],
                    day=state["today"],
                    bank=bank,
                    contact=d["contact"],
                    amount=value,
                    allocations=[dict(id=d["id"], amount=value)],
                )
                for _ in range(2):
                    server.http(port, writer, base + "/" + route, body)
        with server.serve(folder) as port:
            self.assertEqual(server.http(port, writer, base + "/check")["entries"], 6)
            state = server.http(port, writer, base)
            self.assertEqual(state["reports"]["cash"]["closing"], 27000)
            self.assertTrue(
                all(
                    a["balance"] == 0
                    for a in state["acts"]
                    if a["kind"] in ("Invoice", "Bill")
                )
            )
