import io
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import portable
import xero_migration
from qbo_files.test_files import upload
from tests.test_xero_migration import fixture, store

from . import download, save


def example():
    return {
        "company": "Maple Demo",
        "companyId": "demo",
        "confirmed": True,
        "files": [
            upload(
                "Chart of Accounts.csv",
                b"Code,Name,Type\n100,Checking,Bank\n110,Accounts Receivable,Current Asset\n200,Accounts Payable,Current Liability\n300,Capital,Equity\n400,Services,Revenue\n500,Fees,Expense\n",
            ),
            upload(
                "Journal.csv",
                b"Journal ID,Date,Source,Contact,Reference,Account Code,Debit,Credit\n"
                b"1,01/02/2026,Manual Journal,,,100,200,\n1,01/02/2026,Manual Journal,,,300,,200\n"
                b"2,01/02/2026,Receivable Invoice,Maple,INV1,110,125,\n2,01/02/2026,Receivable Invoice,Maple,INV1,400,,125\n"
                b"3,01/02/2026,Payable Invoice,Maple,B1,500,55,\n3,01/02/2026,Payable Invoice,Maple,B1,200,,55\n"
                b"4,01/02/2026,Receivable Payment,Maple,INV1,100,25,\n4,01/02/2026,Receivable Payment,Maple,INV1,110,,25\n",
            ),
            upload(
                "Trial Balance.csv",
                b"Account Code,Debit,Credit\n100,225,\n110,100,\n200,,55\n300,,200\n400,,125\n500,55,\n",
            ),
            upload(
                "Invoices.csv",
                b"ContactName,InvoiceNumber,InvoiceDate,DueDate,Total,AmountDue\nMaple,INV1,01/02/2026,01/15/2026,125,100\n",
            ),
            upload(
                "Bills.csv",
                b"ContactName,InvoiceNumber,InvoiceDate,DueDate,Total,AmountDue\nMaple,B1,01/02/2026,01/15/2026,55,55\n",
            ),
        ],
    }


class TestReports(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "ledger.sqlite"))
        )

    def test_manual_credits_do_not_require_api_collections(self):
        from import_review import review
        from preservation.test_migration_checks import credit

        for vendor in (False, True):
            with self.subTest(vendor=vendor):
                key, _ = save(self.db, credit(vendor=vendor))
                receipt = review(self.db, key)["receipt"]
                self.assertEqual(receipt["fileReview"]["allocations"]["credits"], 1)
                categories = {row["name"]: row for row in receipt["coverage"]}
                self.assertNotIn("CreditNotes", categories)
                self.assertTrue(all(row["state"] == "saved" for row in categories.values()))
                self.assertTrue({"Invoices", "Journals"}.issubset(categories))

    def test_roundtrip(self):
        p = example()
        files = p.pop("files")
        one, rv = save(self.db, dict(p, files=files[:1]))
        self.assertIn("Journal", rv["blocked"])
        key, rv = save(self.db, dict(p, files=files[1:], capture=one))
        self.assertNotIn("blocked", rv)
        result = xero_migration.translate(self.db, key)
        self.assertTrue(json.loads(result[1])["xero"]["trialVerified"])
        self.assertEqual(key, save(self.db, example())[0])
        self.assertEqual(key, save(self.db, dict(p, files=files, capture=key))[0])
        f = rv["originals"][0]
        self.assertEqual(len(download(self.db, key, f["sha256"])[0]), f["bytes"])
        z = io.BytesIO()
        portable.write_zip(self.db, key, z)
        with closing(archive.connect(self.root / "other.sqlite")) as db:
            self.assertEqual(portable.import_zip(db, z, key), key)
            self.assertEqual(xero_migration.translate(db, key), result)

    def test_combined(self):
        key = store(self.db, self.root / "api", fixture())

        def add(value):
            report = f"Code,Debit,Credit\ncash,{value},\nar,100,\nap,,55\ncapital,,200\nsales,,125\nfees,55,\n"
            return save(
                self.db,
                {
                    "company": "Offline Xero demo",
                    "confirmed": True,
                    "capture": key,
                    "files": [upload("Trial Balance.csv", report.encode())],
                },
            )[0]

        with self.assertRaisesRegex(ValueError, "differs"):
            xero_migration.translate(self.db, add("225.01"))
        result = xero_migration.translate(self.db, add("225"))
        self.assertTrue(json.loads(result[1])["xero"]["trialVerified"])
        self.assertEqual(result[0], xero_migration.translate(self.db, key)[0])

    def test_connector_via_api(self):
        from requests.exceptions import Timeout

        from tests.test_qbo_backup import api, crm, server

        from tests.xero_transport import TRIAL, connected_demo

        def on_response(kind, params, response):
            if kind == failure:
                raise Timeout("sensitive provider error")

        folder = self.root / "isolated"
        failure = ""
        with (
            patch.object(crm, "KEY", self.root / "offline.key"),
            connected_demo(self.root, on_response),
            server.serve(folder) as port,
        ):
            setup = api.issue(folder, "setup", "provision")

            def call(suffix, body=None, status=None):
                return server.http(port, setup, "/imports/" + suffix, body, status)

            self.assertTrue(call("xero-connection")["ready"])
            call("xero-backup", {"confirmed": True, "tenantId": "other"}, 400)
            payload = {"confirmed": True, "tenantId": "demo"}
            src = call("xero-backup", payload)
            result = call("verify/" + src["id"], {})
            self.assertEqual(result["journals"], 4)
            self.assertEqual(result["open_invoices_usd"], "100.00")
            self.assertEqual(result["open_bills_usd"], "55.00")
            self.assertFalse(result["trialVerified"])
            trial = TRIAL
            saved = call(
                "xero-files",
                {
                    "company": "Offline Xero demo",
                    "confirmed": True,
                    "capture": src["capture"],
                    "files": [upload("Trial Balance.csv", trial)],
                },
            )
            self.assertTrue(call("verify/" + saved["id"], {})["trialVerified"])
            digest = saved["fileReview"]["originals"][0]["sha256"]
            self.assertEqual(call("originals/" + saved["id"] + "/" + digest), trial)
            failure = "Contacts"
            partial = call("xero-backup", payload)
            self.assertFalse(call("catalog")[0]["canVerify"])
            receipt = call("review/" + partial["id"])["receipt"]
            self.assertTrue(receipt["incompleteRecords"])
            self.assertNotIn("sensitive provider error", str(receipt))
            self.assertEqual(
                next(
                    c["state"] for c in receipt["coverage"] if c["name"] == "Contacts"
                ),
                "unavailable",
            )
            call("verify/" + partial["id"], {}, 400)

    def test_stalled_or_malformed_collection_is_unavailable(self):
        from import_review import review

        from .connection import save_connected
        from tests.xero_transport import connected_demo

        def fault(kind, params, response):
            if kind == "Contacts":
                response._content = b'{"Status":"OK"}'
            if kind == "Items":
                response.status_code = 204
                response._content = b""
            if kind == "Invoices" and int(params["page"]) == 2:
                response._content = first[0]
            elif kind == "Invoices":
                first.append(response.content)
            if kind == "Journals" and int(params["offset"]) == 2:
                response._content = b'{"Status":"OK","Journals":[{"JournalNumber":2}]}'

        first = []
        with connected_demo(self.root, fault) as calls:
            key, _ = save_connected(self.db, {"confirmed": True, "tenantId": "demo"})
        receipt = review(self.db, key)["receipt"]
        self.assertTrue(receipt["incompleteRecords"])
        self.assertEqual(
            {c["name"] for c in receipt["coverage"] if c["state"] == "unavailable"},
            {"Items", "Contacts", "Journals", "Invoices"},
        )
        self.assertEqual(sum(k == "Invoices" for k, _ in calls), 2)
        with self.assertRaises(ValueError):
            xero_migration.translate(self.db, key)

    def test_rate_limited_backup_stops_and_accounts_for_remaining_categories(self):
        from xerotrust.export import EXPORTS

        from import_review import review

        from .connection import save_connected
        from tests.xero_transport import connected_demo

        def fault(kind, params, response):
            if kind == "Contacts":
                response.status_code = 429
                response.headers["retry-after"] = delay

        for delay, retries in [("5", 1), ("3600", 0), ("unknown", 0)]:
            with (
                self.subTest(delay=delay),
                connected_demo(self.root, fault) as calls,
                patch("xerotrust.export.sleep") as sleep,
            ):
                key, _ = save_connected(
                    self.db, {"confirmed": True, "tenantId": "demo"}
                )
                self.assertEqual(sleep.call_count, retries)
                self.assertEqual(
                    [k for k, _ in calls], ["Accounts"] + ["Contacts"] * (1 + retries)
                )
                receipt = review(self.db, key)["receipt"]
                self.assertTrue(receipt["incompleteRecords"])
                self.assertEqual(
                    {
                        c["name"]
                        for c in receipt["coverage"]
                        if c["state"] == "unavailable"
                    },
                    set(EXPORTS) - {"Accounts"},
                )
