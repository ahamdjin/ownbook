"""Offline backup, restore, reconciliation and working-book tests."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import requests
import archive
import import_review
import portable
import qbo_backup as b
from tests import test_qbo as t
from tests.test_accounting_api import test_server as server, api, crm

START, END = "2026-01-01", "2026-03-31"
PAYMENT_PDF = b"%PDF-1.4\nPayment fixture\n%%EOF"
PDF = b"%PDF-1.4\nTest fixture\n%%EOF"
FILE = b"\x89PNG\r\n\x1a\nfixture"
ENV = {
    "QBO_CLIENT_ID": "mock",
    "QBO_CLIENT_SECRET": "mock",
    "QBO_REFRESH_TOKEN": "mock",
    "QBO_REALM_ID": "123",
}


def response(body):
    r = requests.Response()
    r.status_code = 200
    r._content = (
        body if isinstance(body, bytes) else json.dumps(body, indent=2).encode()
    )
    r.encoding = "utf-8"
    return r


class Source:
    def __init__(self):
        self.rows, self.reports = t.fixture()
        self.rows["Customer"].append(dict(Id="C", DisplayName="No activity"))
        self.rows["Account"].append(dict(Id="7", Name="Savings", AccountType="Bank"))
        self.rows["Item"] = [
            dict(
                Id="42",
                Name="Survey",
                Type="Service",
                UnitPrice=1500,
                IncomeAccountRef={"value": "3"},
            )
        ]
        self.rows["Estimate"] = [dict(Id="10", TotalAmt=4500)]
        self.rows["Invoice"][0].update(
            DueDate="2026-03-01",
            Line=[
                dict(
                    Amount=4500,
                    Description="Site survey",
                    DetailType="SalesItemLineDetail",
                    SalesItemLineDetail=dict(
                        Qty=3, UnitPrice=1500, ItemRef={"value": "42"}
                    ),
                )
            ],
        )
        self.rows["Attachable"] = [
            dict(
                Id="9",
                FileName="scan.png",
                Size=len(FILE),
                TempDownloadUri="https://example.invalid/test",
                AttachableRef=[dict(EntityRef=dict(type="Invoice", value="10"))],
            )
        ]
        self.failed = set()
        self.opening = {}
        self.closing = {
            "1": "2700.01",
            "2": "3349.99",
            "3": "-6850",
            "4": "-150",
            "5": "900",
            "6": "50",
        }
        self.calls = []

    def __call__(self, path, params, accept="application/json"):
        self.calls.append(path)
        if path in self.failed:
            raise requests.Timeout("secret")
        if path == "companyinfo/123":
            return response(dict(CompanyInfo=dict(CompanyName="Test Company")))
        if path == "entitlements":
            assert accept == "application/xml"
            return response(
                b'<EntitlementsResponse><PlanName>Test</PlanName><Entitlement id="7"><name>Projects</name><term>Off</term></Entitlement></EntitlementsResponse>'
            )
        if path == "cdc":
            return response({"CDCResponse": [{"QueryResponse": [{}]}]})
        if path == "preferences":
            return response({"Preferences": {"MultiCurrencyEnabled": False}})
        if path == "taxclassification":
            return response({"QueryResponse": {"TaxClassification": []}})
        if path == "query":
            q = params["query"]
            name = q.split()[3]
            records = self.rows.get(name, [])
            if q.startswith("SELECT COUNT(*) "):
                return response({"QueryResponse": {"totalCount": len(records)}})
            pos = int(q.split("STARTPOSITION ")[1].split()[0])
            portion = records[pos - 1 : pos - 1 + 1000]
            key = "CreditCardPaymentTxn" if name == "CreditCardPayment" else name
            return response(
                {
                    "QueryResponse": {
                        key: portion,
                        "startPosition": pos,
                        "maxResults": len(portion),
                        "totalCount": len(records),
                    }
                }
            )
        if path == "payment/12/pdf":
            assert accept == "application/pdf"
            return response(PAYMENT_PDF)
        if path.endswith("/pdf"):
            return response(PDF)
        if path.count("/") == 1 and path.rsplit("/", 1)[1].isdigit():
            # Explicit references may point to a deleted or absent record.
            missing = response({"Fault": {"Error": [{"code": "610"}]}})
            missing.status_code = 404
            missing.raise_for_status()
        assert path.startswith("reports/")
        name = path.split("/")[-1]
        report = self.reports.get(
            name, dict(Header=dict(ReportName=name), Rows={"Row": []})
        )
        report["Header"].update(
            StartPeriod=params.get("start_date", params.get("report_date")),
            EndPeriod=params.get("end_date", params.get("report_date")),
            ReportBasis="Accrual",
            Currency="USD",
        )
        if name == "TrialBalance":
            values = self.closing if params["end_date"] == END else self.opening
            report["Header"]["Option"] = [
                dict(Name="NoReportData", Value=str(not values).lower())
            ]
            report["Columns"] = dict(
                Column=[dict(ColTitle=k) for k in ("Account", "Debit", "Credit")]
            )
            for uid, v in values.items():
                report["Rows"]["Row"].append(
                    dict(
                        ColData=[
                            dict(id=uid),
                            dict(value="" if v[0] == "-" else v),
                            dict(value=v[1:] if v[0] == "-" else ""),
                        ]
                    )
                )
        return response(report)


class Backup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.tmp / "archive.sqlite"))
        )
        self.source = Source()
        self.enterContext(patch.dict(os.environ, ENV))
        self.enterContext(patch.object(b, "connection", return_value=self.source))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(crm, "KEY", self.tmp / "none"))

    def capture(self):
        return b.backup(self.db, "123", "sandbox", START, END, self.tmp / "unused")

    def test_originals_and_restore(self):
        # Capture identities include the exact CDC request window.
        when = b.changes.start_time()
        self.enterContext(patch.object(b.changes,"start_time",return_value=when))
        self.source.rows["Customer"] += [
            dict(Id=str(i), DisplayName="Customer " + str(i)) for i in range(1000)
        ]
        key, info = self.capture()
        self.assertEqual(info["counts"]["Customer"], 1003)
        self.assertEqual(set(info["blocked"]), {"InventoryAdjustment", "ChangeOrder"})
        self.assertEqual(len(info["datasets"]["Customer"]["responses"]), 2)
        self.assertEqual(
            len(info["datasets"]), len(b.ENTITIES_ALL) + len(b.REPORTS_ALL) + 2
        )
        self.assertEqual(info["documents"], dict(requested=5, saved=5))
        self.assertEqual(self.capture()[0], key)
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            self.assertEqual(
                z.read("capture/raw/000001-Account.json"),
                self.source(
                    "query", {"query": "SELECT * FROM Account STARTPOSITION 1"}
                ).content,
            )
            self.assertTrue(
                any(z.read(k) == FILE for k in z.namelist() if k.endswith(".bin"))
            )
            self.assertIn("capture/estimate.jsonl", z.namelist())
            receipt = json.loads(z.read("receipt.json"))
            self.assertEqual(receipt["application"], "OwnBook")
            self.assertEqual(receipt["provider"], "QuickBooks Online")
            self.assertEqual(self.source.calls.count("payment/12/pdf"), 2)
            self.assertEqual(
                z.read(
                    next(k for k in z.namelist() if k.endswith("-Entitlements.xml"))
                ),
                self.source("entitlements", {}, "application/xml").content,
            )
            self.assertEqual(
                json.loads(z.read("capture/entitlements.jsonl"))["PlanName"], "Test"
            )
            broken = io.BytesIO()
            with zipfile.ZipFile(broken, "w") as out:
                for k in z.namelist():
                    out.writestr(
                        k, b"{}" if k.endswith("/invoice.jsonl") else z.read(k)
                    )
        with closing(archive.connect(self.tmp / "restored.sqlite")) as second:
            with self.assertRaisesRegex(ValueError, "Damaged backup"):
                portable.import_zip(second, broken, key)
            self.assertEqual(portable.import_zip(second, stream, key), key)
            self.assertEqual(
                dict(b.c.verified_files(self.db, key)),
                dict(b.c.verified_files(second, key)),
            )
            restored = import_review.review(second, key)["receipt"]
            item = next(
                d for d in restored["documentIndex"] if d["entity"] == "Payment"
            )
            self.assertEqual(item["links"][0]["title"], "P1")
            self.assertEqual(
                import_review.source_documents.download(second, key, item["index"])[0],
                PAYMENT_PDF,
            )
            report = t.q.migrate(second, key, self.tmp / "checked.sqlite")
            self.assertEqual(report["journals"], 5)
            self.assertEqual(report["open_invoices_usd"], "3349.99")

    def test_failures_are_visible(self):
        self.source.failed.update(
            ["invoice/10/pdf", "reports/ProfitAndLoss", "reports/GeneralLedger"]
        )
        key, info = self.capture()
        receipt = import_review.review(self.db, key)["receipt"]
        self.assertEqual(len(receipt["documentErrors"]), 1)
        self.assertIn("GeneralLedger", info["blocked"])
        self.assertIn("ProfitAndLoss", info["blocked"])
        self.assertNotIn("secret", str(receipt))
        with self.assertRaisesRegex(ValueError, "Missing ledger inputs"):
            t.q.convert(self.db, key)
        portable.write_zip(self.db, key, io.BytesIO())

    def test_opening_and_closing_guard(self):
        self.source.opening = {"1": "500", "4": "-500"}
        with self.assertRaisesRegex(ValueError, "Opening balances"):
            t.q.convert(self.db, self.capture()[0])
        self.source.opening = {}
        self.source.closing.update({"1": "2700.00", "2": "3350.00"})
        with self.assertRaisesRegex(ValueError, "Ending trial"):
            t.q.convert(self.db, self.capture()[0])

    def test_linked_read_and_period_split(self):
        self.source.rows["Invoice"][0]["LinkedTxn"].append(
            dict(TxnId="77", TxnType="ChangeOrder")
        )

        def get(path, params, accept="application/json"):
            if path == "changeorder/77":
                return response(dict(ChangeOrder=dict(Id="77")))
            return self.source(path, params, accept)

        out = self.tmp / "split"
        out.mkdir()
        receipt = b.Capture(out, "123", "sandbox", START, "2026-12-31", get).run()
        self.assertEqual(receipt["counts"]["ChangeOrder"], 1)
        self.assertIn("ChangeOrder", receipt["blocked"])
        self.assertEqual(receipt["counts"]["JournalReport"], 3)
        self.assertEqual(receipt["counts"]["TrialBalance"], 1)

    def test_catalog_explains_unusable_connected_capture(self):
        self.source.failed.add("reports/GeneralLedger")
        folder = self.tmp / "books"
        with server.serve(folder) as port:
            setup = api.issue(folder, "setup", "provision")
            base = "/imports/"
            item = server.http(port, setup, base+"backup", {"from": START, "through": END})
            row, = [r for r in server.http(port, setup, base+"catalog") if r["id"] == item["id"]]
            self.assertFalse(row["canVerify"])
            self.assertIn("General ledger", row["verificationBlocker"])
            self.assertTrue(server.http(port, setup, base+"download/"+row["id"]).startswith(b"PK"))

    def test_http_round_trip(self):
        folder = self.tmp / "books"
        with server.serve(folder) as port:
            setup = api.issue(folder, "setup", "provision")

            def call(route, body=None):
                return server.http(port, setup, "/imports/" + route, body)

            self.assertTrue(call("connection")["ready"])
            self.assertEqual(call("progress"), {"running": False})
            checkpoints = []
            from qbo_recovery import Checkpoint
            original = Checkpoint.document

            def observe(checkpoint, *args, **kwargs):
                original(checkpoint, *args, **kwargs)
                checkpoints.append(call("progress"))

            with patch.object(Checkpoint, "document", observe):
                token = call("backup", {"from": START, "through": END})["id"]
            self.assertEqual(call("progress"), {"running": False})
            self.assertTrue(all(x["running"] and x["recordsFinished"] for x in checkpoints))
            self.assertGreater(checkpoints[-1]["responses"], 0)
            self.assertEqual(checkpoints[-1]["savedFiles"], 5)
            data = call("review/" + token)
            self.assertEqual(data["receipt"]["documents"]["saved"], 5)
            self.assertFalse(call("catalog")[0]["source"])
            self.assertEqual(call("verify/" + token, {})["journals"], 5)
            self.assertTrue(call("download/" + token).startswith(b"PK"))
            source = call("catalog")[0]["source"]
            key = server.http(
                port, setup, "/books", dict(source=source, name="Restored")
            )["id"]
            auth = api.issue(folder, key, "read")
            base = "/books/" + key
            server.http(port, auth, "/imports/download/" + token, status=403)
            state = server.http(port, auth, base)
            doc = next(a for a in state["acts"] if a["num"] == "10")
            payment = next(a for a in state["acts"] if a["num"] == "12")
            (source_file,) = payment["detail"]["sourceFiles"]
            self.assertTrue(source_file["rendered"])
            self.assertEqual(
                server.http(port, auth, base + "/files/" + source_file["id"]),
                PAYMENT_PDF,
            )
            self.assertEqual(len(state["contacts"]), 4)
            self.assertEqual(state["products"][0]["name"], "Survey")
            self.assertIn("Savings", [x["name"] for x in state["accounts"]])
            self.assertEqual(doc["detail"]["items"][0]["qty"], 3)
            self.assertEqual(len(doc["detail"]["sourceFiles"]), 2)
            self.assertEqual(
                server.http(port, auth, base + "/invoices/" + str(doc["id"]) + "/pdf"),
                PDF,
            )
            self.assertEqual(server.http(port, auth, base + "/check")["entries"], 5)

        # Reopen on a new local server, settle both open items, then check again.
        with server.serve(folder) as port:
            writer = api.issue(folder, key, "write")
            for num, route, value in [
                ("10", "receipts", "1500"),
                ("13", "bill-payments", "150"),
            ]:
                state = server.http(port, writer, base)
                bank = next(
                    a["id"] for a in state["accounts"] if a["name"] == "Checking"
                )
                doc = next(a for a in state["acts"] if a["num"] == num)
                body = dict(
                    request="settle-imported-" + num,
                    version=state["company"]["version"],
                    day=state["today"],
                    bank=bank,
                    contact=doc["contact"],
                    amount=value,
                    allocations=[dict(id=doc["id"], amount=value)],
                )
                server.http(port, writer, base + "/" + route, body)
                state = server.http(port, writer, base)
                self.assertEqual(
                    next(a for a in state["acts"] if a["num"] == num)["balance"], 0
                )
            self.assertEqual(server.http(port, writer, base + "/check")["entries"], 7)
            self.assertEqual(state["reports"]["cash"]["closing"], 405001)
            with closing(sqlite3.connect(folder / (key + ".sqlite"))) as damaged:
                damaged.execute(
                    "UPDATE invoice_files SET content=? WHERE id=?",
                    (b"damaged", source_file["id"]),
                )
                damaged.commit()
            server.http(port, writer, base + "/files/" + source_file["id"], status=400)

    def test_card_and_empty_secondary_requests(self):
        self.source.rows["CreditCardPayment"] = [
            dict(Id="97", TxnDate="2026-03-10", Amount=25)
        ]
        self.source.rows["Account"].append(
            dict(Id="8", Name="Credit card", AccountType="Credit Card")
        )
        import copy

        for obj in self.source.reports.values():
            entries = obj["Rows"]["Row"]
            for side, account in [(5, "8"), (6, "1")]:
                row = copy.deepcopy(entries[0])
                cells = row["ColData"]
                cells[0]["value"] = "2026-03-10"
                cells[1] = dict(value="Credit Card Payment", id="97")
                cells[2] = cells[3] = dict(value="")
                cells[4]["id"] = account
                cells[5]["value"] = cells[6]["value"] = ""
                cells[side]["value"] = "25"
                entries.append(row)
        self.source.closing.update({"8": "25", "1": "2675.01"})
        key, info = self.capture()
        self.assertEqual(info["counts"]["CreditCardPayment"], 1)
        self.assertEqual(
            t.q.migrate(self.db, key, self.tmp / "card.sqlite")["journals"], 6
        )
