import base64
import csv
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

import archive
import import_review
import portable
import qbo_migration
from tests.test_qbo_backup import api, crm, server

from . import save
from .reader import amount

ROOT = Path(__file__).resolve().parents[1] / "examples"


def upload(name, blob):
    return {"name": name, "data": base64.b64encode(blob).decode()}


def fixture():
    data = io.BytesIO()
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Journal"
    sheet.append(["Northline Consulting"])
    sheet.append(["Journal"])
    sheet.append(
        [
            "Transaction ID",
            "Date",
            "Transaction Type",
            "Num",
            "Name",
            "Memo/Description",
            "Account",
            "Debit",
            "Credit",
        ]
    )
    with (ROOT / "journal.csv").open() as f:
        records = list(csv.reader(f))[1:]
    for row in records:
        sheet.append(row[:7] + [float(x) if x else None for x in row[7:]])
    sheet.append(["TOTAL"])
    wb.save(data)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("reports/Journal.xlsx", data.getvalue())
        z.writestr(
            "Customers.csv", "Customer,Email\nJuniper Studio,example@example.com\n"
        )
        z.writestr(
            "Products and services.csv",
            "Product/Service,Type,Income Account,Sales Price\nSurvey,Service,Consulting income,25\n",
        )
        z.writestr(
            "Account List.csv",
            "Account,Type\n"
            + "".join(
                n
                + ","
                + next(k for k, v in qbo_migration.ROLES.items() if v == role)
                + "\n"
                for n, role in json.loads((ROOT / "accounts.json").read_bytes()).items()
            ),
        )
    trial = "Trial Balance\nAccount,Debit,Credit\n"
    for n, amt in json.loads((ROOT / "controls.json").read_bytes())["movement"].items():
        trial += n + "," + (amt + "," if int(amt) > 0 else "," + amt[1:]) + "\n"
    return {
        "company": "Northline Consulting",
        "companyId": "987654",
        "from": "2026-01-01",
        "through": "2026-12-31",
        "confirmed": True,
        "files": [
            upload("QuickBooks.zip", stream.getvalue()),
            upload("Trial Balance.csv", trial.encode()),
            upload(
                "Payments.csv",
                b"Payment No,Applied To,Amount Applied\nPMT-77,INV-1042,3000\n",
            ),
        ],
    }


class Files(unittest.TestCase):
    def test_catalog_trial_requires_verified_capture_and_actual_trial(self):
        verified = import_review.closing_trial_verified
        controls = {"qbo": {"capture": "checked"}}
        review = {"manual": True, "reports": [{"kind": "TrialBalance", "rows": 5}]}
        meta = {"profile": "qbo-files-v1", "fileReview": review}
        self.assertTrue(verified(controls, meta, "checked"))
        self.assertFalse(verified(controls, meta, "replacement"))
        for change in ({"storageOnly": True}, {"blocked": "mismatch"},
                       {"reports": [{"kind": "TrialBalance", "rows": 0}]},
                       {"reports": [{"kind": "GeneralLedger", "rows": 5}]}):
            self.assertFalse(verified(controls, dict(meta, fileReview=review | change), "checked"))
        for provider in ("qbo", "xero"):
            for flag in (False, True):
                existing = {provider: {"capture": "checked", "trialVerified": flag}}
                self.assertEqual(verified(existing, {}, "checked"), flag)

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.db = archive.connect(self.root / "db")
        self.addCleanup(self.db.close)

    def test_independent_open_reports_and_matching_by_document(self):
        p = fixture()
        invoices = (
            b"Open Invoices\nDate,Transaction Type,Num,Customer,Due Date,Open Balance\n"
            b"12/02/2026,Invoice,INV-1042,Juniper Studio,12/31/2026,1500\n"
            b"12/08/2026,Invoice,INV-1043,Willow Partners,,2350\n"
        )
        bills = b"Vendor,Bill no,Open Balance\nCedar Office,B-138,950\n"
        def save_reports(rows, vendor=bills):
            return save(self.db, dict(p, files=p["files"]+[
                upload("Open Invoices.csv", rows), upload("Unpaid Bills.csv", vendor)
            ]))
        key, review = save_reports(invoices)
        self.assertEqual(review["openChecks"]["OpenInvoices"], dict(count=2, cents=385000))
        self.assertEqual(review["openChecks"]["UnpaidBills"], dict(count=1, cents=95000))
        _, raw = qbo_migration.convert(self.db, key)
        doc = import_review.enrich(self.db, json.loads(raw))["Invoice"]["T102"]
        self.assertEqual(doc["DueDate"], "2026-12-31")
        for rows in (invoices.replace(b"1500", b"1499").replace(b"2350", b"2351"),
                     invoices + invoices.splitlines(keepends=True)[2],
                     invoices.rsplit(b"12/08",1)[0],
                     invoices.replace(b"Juniper Studio", b"Wrong customer")):
            bad, blocked = save_reports(rows)
            self.assertIn("blocked", blocked)
            with self.assertRaises(ValueError):
                qbo_migration.convert(self.db, bad)
        self.assertIn("blocked", save_reports(invoices, bills.replace(b"950", b"951"))[1])

    def test_unnumbered_bill_never_matches_by_amount(self):
        from .open_items import check
        groups={"UnpaidBills":[dict(_label="Office", _title="Bills", _row="1", name="Office",
                                    date="2026-01-02", balance="55")]}
        bill=dict(Balance="55", VendorRef={"value":"V"},TxnDate="2026-01-02")
        data={"Vendor":{"V":{"DisplayName":"Office"}},"Bill":{"1":bill}}
        self.assertEqual(check(groups,data,"2026-01-02")["UnpaidBills"]["cents"],5500)
        data["Bill"]["2"]=dict(bill,Balance="20")
        with self.assertRaisesRegex(ValueError,"unique"):
            check(groups,data,"2026-01-02")

    def test_missing_links_restore_retry(self):
        payload = fixture()
        # Retry the exact same upload. A new XLSX gets a fresh modification
        # timestamp and must keep its own original bytes in the archive.
        original = deepcopy(payload)
        payment = payload["files"].pop()
        key, result = save(self.db, payload)
        self.assertIn("allocations", result["blocked"])
        with self.assertRaises(ValueError):
            qbo_migration.convert(self.db, key)
        payload.update(capture=key, files=[payment])
        key, report = save(self.db, payload)
        self.assertEqual(report.get("transactions"), 6, report)
        self.assertEqual(save(self.db, original)[0], key)
        buf = io.BytesIO()
        portable.write_zip(self.db, key, buf)
        with closing(archive.connect(self.root / "copy")) as db:
            self.assertEqual(portable.import_zip(db, buf, key), key)
            self.assertEqual(
                qbo_migration.convert(db, key), qbo_migration.convert(self.db, key)
            )

    def test_correct_a_report_without_mutating_prior_or_losing_a_sheet(self):
        p = fixture()
        original = deepcopy(p)
        correct = p["files"][1]
        p["files"][1] = upload("Trial Balance.csv", b"Account,Debit,Credit\nChecking,1,\n")
        first, review = save(self.db, p)
        self.assertIn("disagrees", review["blocked"])
        by_name = {r["name"]: r["sha256"] for r in review["originals"]}
        patch = dict(p, capture=first, replaceOriginal=by_name["Trial Balance.csv"], files=[correct])
        with self.assertRaisesRegex(ValueError, "missing reports"):
            save(self.db, dict(patch, files=[upload("unrelated.txt", b"note")]))
        with self.assertRaisesRegex(ValueError, "uploaded original from this backup"):
            save(self.db, dict(patch, replaceOriginal="a"*64))
        with self.assertRaisesRegex(ValueError, "original version"):
            save(self.db, dict(patch, files=[p["files"][1]]))
        fixed, result = save(self.db, patch)
        self.assertNotEqual(first, fixed)
        self.assertEqual(result["transactions"], 6)
        self.assertEqual(fixed, save(self.db, original)[0])
        qbo_migration.convert(self.db, fixed)
        with self.assertRaises(ValueError):
            qbo_migration.convert(self.db, first)
        self.assertEqual(first, save(self.db, p)[0])

    def test_duplicate_bytes_cannot_silently_discard_another_named_list(self):
        p = fixture()
        p["files"] = [upload(name,b"Name,Email\nAda,a@example.com\n")
                      for name in ("Customers.csv","Vendors.csv")]
        with self.assertRaisesRegex(ValueError, "identical content"):
            save(self.db, p)

    def test_mismatch(self):
        p = fixture()
        p["files"][1] = upload(
            "Trial Balance.csv", b"Account,Debit,Credit\nChecking,1,\n"
        )
        key, report = save(self.db, p)
        self.assertIn("disagrees", report["blocked"])
        with self.assertRaises(ValueError):
            qbo_migration.convert(self.db, key)
        for val in ("bad", "10,0", "1.001", "nan"):
            with self.assertRaises(ValueError):
                amount(val)

    @patch.object(crm, "directory", return_value={})
    def test_working_book(self, _):
        folder = self.root / "dest"
        folder.mkdir()
        with server.serve(folder) as port:
            setup = api.issue(folder, "setup", "provision")

            def call(path, body=None):
                return server.http(port, setup, path, body)

            self.payload = fixture()
            stored = call("/imports/quickbooks-files", self.payload)
            self.assertNotIn("blocked", stored["fileReview"])
            for row in stored["fileReview"]["originals"]:
                blob = call("/imports/originals/" + stored["id"] + "/" + row["sha256"])
                self.assertEqual(len(blob), row["bytes"])
                self.assertIn(
                    base64.b64encode(blob).decode(),
                    {f["data"] for f in self.payload["files"]},
                )
            self.assertFalse(call("/imports/catalog")[0]["trialVerified"])
            result = call("/imports/verify/" + stored["id"], {})
            self.assertTrue(result["workingBookVerified"])
            self.assertEqual(result["open_invoices_usd"], "3850.00")
            self.assertEqual(result["open_bills_usd"], "950.00")
            reviewed = call("/imports/catalog")[0]
            self.assertTrue(reviewed["trialVerified"])
            self.assertEqual(reviewed["outstandingCents"], {"Invoice": 385000, "Bill": 95000})
            source = reviewed["source"]
            from tryton_engine import cluster
            # Simulate a full Colima volume between verification and creation.
            with patch("tryton_engine.enabled", return_value=True), patch.object(
                cluster, "database_free_bytes", return_value=0
            ):
                with self.assertRaisesRegex(ValueError, "Low space on the accounting database"):
                    call("/imports/verify/" + stored["id"], {})
                with self.assertRaisesRegex(ValueError, "Low space on the accounting database"):
                    call("/books", {"name": "Northline", "source": source})
                self.assertEqual(call("/imports/catalog")[0]["source"], source)
                for row in stored["fileReview"]["originals"]:
                    data = call("/imports/originals/" + stored["id"] + "/" + row["sha256"])
                    self.assertIn(base64.b64encode(data).decode(), {f["data"] for f in self.payload["files"]})
            uid = call("/books", {"name": "Northline", "source": source})["id"]
            writer = api.issue(folder, uid, "write")
            base = "/books/" + uid
        with server.serve(folder) as port:
            for number, route, value in [
                ("T102", "receipts", "1500"),
                ("T103", "bill-payments", "950"),
            ]:
                state = server.http(port, writer, base)
                self.assertEqual(len(state["products"]), 1)
                a = next(a for a in state["acts"] if a["num"] == number)
                bank = next(b["id"] for b in state["accounts"] if b["role"] == "BANK")
                body = {
                    "request": "settle-" + number,
                    "version": state["company"]["version"],
                    "day": state["today"],
                    "contact": a["contact"],
                    "bank": bank,
                    "amount": value,
                    "allocations": [{"id": a["id"], "amount": value}],
                }
                for i in range(2):
                    server.http(port, writer, base + "/" + route, body)
        with server.serve(folder) as port:
            self.assertEqual(server.http(port, writer, base + "/check")["entries"], 8)
            self.assertTrue(
                all(
                    x["balance"] == 0
                    for x in server.http(port, writer, base)["acts"]
                    if x["num"] in ("T102", "T103")
                )
            )

    def test_combined_and_production_routing(self):
        import os

        import qbo_backup as b
        from tests.test_qbo_backup import END, ENV, FILE, START, Source

        folder = self.root / "mixed"
        with (
            patch.dict(
                os.environ, dict(ENV, OWNBOOK_QBO_ENVIRONMENT="production")
            ),
            patch.object(b, "connection", return_value=Source()) as connection,
            patch.object(b, "signed_file", return_value=FILE),
            patch.object(crm, "KEY", self.root / "none"),
            server.serve(folder) as port,
        ):
            setup = api.issue(folder, "setup", "provision")

            def call(route, body=None, status=None):
                return server.http(port, setup, "/imports/" + route, body, status)

            self.assertEqual(call("connection")["environment"], "production")
            params = {"from": START, "through": END}
            call("backup", params, 400)
            connection.assert_not_called()
            base = call("backup", dict(params, environment="production"))
            self.assertEqual(connection.call_args.args[:2], ("123", "production"))
            row = call("catalog")[0]
            payload = {
                "company": row["name"],
                "capture": base["capture"],
                "confirmed": True,
            }
            report = b"Account,Debit,Credit\nChecking,2700.01,\nAR,3349.99,\nDesign,,6850\nAP,,150\nMaterials,900,\nFreight,50,\n"
            contacts = upload(
                "Customers.csv", b"Customer,Email\nJuniper,customer@example.test\n"
            )

            def merge(data):
                return call(
                    "quickbooks-files",
                    dict(payload, files=[contacts, upload("Trial Balance.csv", data)]),
                )

            saved = merge(report)
            self.assertEqual(saved["capture"], merge(report)["capture"])
            self.assertEqual(call("verify/" + saved["id"], {})["journals"], 5)
            extra = call(
                "supplements/" + base["id"],
                {
                    "capture": base["capture"],
                    "files": [dict(upload("extra.txt", b"retained"), category="Other")],
                },
            )
            payload["capture"] = extra["capture"]
            supplemented = merge(report)
            self.assertEqual(
                call("supplements/" + supplemented["id"] + "/1"), b"retained"
            )
            self.assertEqual(call("verify/" + supplemented["id"], {})["journals"], 5)
            wrong = merge(report.replace(b"2700.01", b"2700.02"))
            call("verify/" + wrong["id"], {}, 400)
            self.assertFalse(call("catalog")[0]["source"])
            original = next(f for f in wrong["fileReview"]["originals"]
                            if f["name"] == "Trial Balance.csv")
            fixed = call("quickbooks-files", dict(
                payload, capture=wrong["capture"], replaceOriginal=original["sha256"],
                files=[upload("Trial Balance.csv", report)]))
            self.assertEqual(fixed["capture"], supplemented["capture"])
            self.assertEqual(call("verify/" + fixed["id"], {})["journals"], 5)
            self.assertEqual(call("supplements/" + fixed["id"] + "/1"), b"retained")
            call("verify/" + wrong["id"], {}, 400)
            with closing(archive.connect(folder / "imports" / "archive.sqlite")) as db:
                for key, expected in [
                    (saved["capture"], "customer@example.test"),
                    (base["capture"], None),
                ]:
                    _, data = qbo_migration.convert(db, key)
                    obj = import_review.enrich(db, json.loads(data))["Customer"]["A"]
                    self.assertEqual(
                        obj.get("PrimaryEmailAddr", {}).get("Address"), expected
                    )

    def test_manual_matching(self):
        p = fixture()
        p["files"].pop()
        key, review = save(self.db, p)
        [match] = review["pending"]
        self.assertEqual(match["id"], "T104")
        self.assertEqual([d["id"] for d in match["options"]], ["T102"])

        def apply(target, value):
            csv = f"Payment ID,Target ID,Amount Applied\nT104,{target},{value}\n"
            return save(
                self.db,
                dict(p, capture=key, files=[upload("matches.csv", csv.encode())]),
            )

        self.assertIn("blocked", apply("T106", "3000")[1])
        self.assertIn("blocked", apply("T102", "3001")[1])
        self.assertEqual(apply("T102", "1000")[1]["pending"][0]["remaining"], "2000.00")
        fixed, result = apply("T102", "3000")
        self.assertEqual(result["transactions"], 6)
        qbo_migration.convert(self.db, fixed)
        with self.assertRaises(ValueError):
            qbo_migration.convert(self.db, key)

    def test_grouped_and_due_dates(self):
        p = fixture()
        p["files"] = [
            upload(
                "Journal.csv",
                b"Journal\n,Date,Transaction Type,Num,Name,Account,Debit,Credit,Due Date\n1,12/01/2026,Invoice,123,Lee,AR,125,,12/15/2026\n,,,,,Sales,,125,\nTotal for 1,,,,,,125,125,\n",
            ),
            upload(
                "Account List.csv",
                b"Account,Type\nAR,Accounts Receivable (A/R)\nSales,Income\n",
            ),
            upload(
                "General Ledger.csv",
                b",Transaction Date,Transaction Type,Amount\nAR,,,\n,12/01/2026,Invoice,125\nSales,,,\n,12/01/2026,Invoice,125\n",
            ),
            upload(
                "Transaction List.csv",
                b"Date,Transaction Type,Amount\n12/01/2026,Invoice,125\n",
            ),
        ]
        key, review = save(self.db, p)
        self.assertEqual(review.get("transactions"), 1, review)
        self.assertIn("Archive only", [r["kind"] for r in review["reports"]])
        _, data = qbo_migration.convert(self.db, key)
        self.assertEqual(
            import_review.enrich(self.db, json.loads(data))["Invoice"]["1"]["DueDate"],
            "2026-12-15",
        )

    def test_shared_company_identity(self):
        import company_sources

        p = fixture()
        for env in ("sandbox", "production"):
            key, _review = save(self.db, dict(p, companyType=env))
            _, raw = qbo_migration.convert(self.db, key)
            identity = company_sources.identity(self.db, json.loads(raw))
            self.assertEqual(
                identity,
                company_sources.identity(
                    self.db, {"qbo": {"environment": env, "realm": p["companyId"]}}
                ),
            )
            if env == "sandbox":
                sandbox = identity
            else:
                self.assertNotEqual(identity, sandbox)
