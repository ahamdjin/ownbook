"""Local backup through real HTTP, portable restore, verification and payments."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import requests

import archive
import import_review
import operations
import portable
import qbo_backup as b
from tests.test_qbo_backup import api, server, crm, FILE, ENV, END, PDF, response
from tests.test_qbo_history import FROM, History


class FieldHistory(History):
    def __init__(self):
        super().__init__()
        self.rows["Customer"][-1]["CustomField"] = [
            dict(DefinitionId="1", Name="Customer code", StringValue="000043")
        ]
        self.rows["Vendor"].append(
            dict(
                Id="idle-v",
                DisplayName="Idle vendor",
                CustomField=[
                    dict(DefinitionId="1", Name="Preferred", BooleanValue=False)
                ],
            )
        )
        self.rows["Invoice"][0]["CustomField"] = [dict(DefinitionId="1", NumberValue=0)]
        self.rows["Invoice"][0]["Line"][0]["CustomField"] = [
            dict(DefinitionId="1", Name="Line code", StringValue="A-001")
        ]
        self.rows["Bill"][0]["CustomField"] = [
            dict(DefinitionId="1", StringValue="P-012")
        ]

    def __call__(self, path, params, accept="application/json"):
        if path == "preferences":
            return response(
                {
                    "Preferences": {
                        "CustomField": [
                            dict(
                                Name="SalesFormsPrefs.SalesCustomName1",
                                StringValue="Project phase",
                            ),
                            dict(
                                Name="PurchasePrefs.PurchaseCustomName1",
                                StringValue="PO reference",
                            ),
                        ]
                    }
                }
            )
        return super().__call__(path, params, accept)


class BalanceProof(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(crm, "KEY", self.root / "offline.key"))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.dict(os.environ, ENV))

    def test_fiscal_rollover_and_changed_destination(self):
        src = History("2025-03-01")
        src.opening = {"2": "4500", "4": "-950", "8": "-3550"}
        src.closing = {
            "1": "2700.01",
            "2": "3349.99",
            "3": "-2350",
            "4": "-150",
            "8": "-3550",
        }
        db = self.enterContext(closing(archive.connect(self.root / "archive.sqlite")))
        with patch.object(b, "connection", return_value=src):
            key, _ = b.backup(db, "123", "sandbox", FROM, END, self.root / "unused")
        report = import_review.verify_workspace(db, key, self.root)
        rows = {r["id"]: r for r in report["balanceProof"]["accounts"]}
        self.assertEqual(
            rows["8"]["opening"],
            dict(
                source="-3550.00",
                posted="0.00",
                presentation="-3550.00",
                comparable="-3550.00",
            ),
        )
        self.assertEqual(rows["3"]["closing"]["posted"], "-6850.00")
        self.assertEqual(rows["3"]["closing"]["comparable"], "-2350.00")
        self.assertEqual(report["journals"], 5)
        snapshot = report["snapshot"]
        controls, _ = archive.read(db, snapshot)
        dest = self.root / "destination"
        original = operations.seed_import

        def move_date(conn, *args):
            original(conn, *args)
            conn.exec_driver_sql("""UPDATE "transaction" SET transaction_date='2025-03-02'
                WHERE transaction_no='10'""")

        with patch.object(operations, "seed_import", move_date):
            with self.assertRaisesRegex(ValueError, "Working postings"):
                operations.initialize(
                    dest, "Drift", source=(db, snapshot, controls["qbo"]["roles"])
                )
            self.assertFalse(list(dest.glob("*.sqlite")))
            with self.assertRaisesRegex(ValueError, "Working postings"):
                import_review.verify_workspace(db, key, self.root / "retry")
        self.assertIsNone(import_review.checked_receipt(db, key))
        stream = io.BytesIO()
        portable.write_zip(db, key, stream)
        with zipfile.ZipFile(stream) as z:
            self.assertNotIn("Browse/Balances/index.html", z.namelist())
            self.assertTrue(z.read("capture/trial_balance.jsonl"))

    def test_http_restore_and_retry(self):
        src, dest = self.root / "source", self.root / "fresh"
        with (
            server.serve(src) as port,
            patch.object(b, "connection", return_value=FieldHistory()),
        ):
            setup = api.issue(src, "setup", "provision")
            record = server.http(
                port, setup, "/imports/backup", {"from": FROM, "through": END}
            )
            key = record["capture"]
            raw = server.http(port, setup, "/imports/download/" + record["id"])
        with server.serve(dest) as port:
            setup = api.issue(dest, "setup", "provision")

            def call(path, body=None):
                return server.http(port, setup, "/imports/" + path, body)

            def restore(blob):
                res = requests.post(
                    f"http://127.0.0.1:{port}/api/v1/imports/restore/{key}",
                    headers={
                        "Authorization": "Bearer " + setup,
                        "Content-Type": "application/zip",
                    },
                    data=blob,
                    timeout=30,
                )
                self.assertEqual(res.status_code, 200, res.text[:150])
                return res.json()["id"]

            token = restore(raw)
            self.assertEqual(token, restore(raw))
            self.assertFalse(call("catalog")[0]["source"])
            proof = call("verify/" + token, {})["balanceProof"]
            receipt = call("review/" + token)["receipt"]
            self.assertEqual(receipt["customFields"]["values"], 5)
            self.assertEqual(proof, call("review/" + token)["receipt"]["balanceProof"])
            self.assertEqual(
                (proof["openingDate"], proof["closingDate"]), ("2026-01-31", END)
            )
            rows = {r["id"]: r for r in proof["accounts"]}
            self.assertEqual(len(rows), 8)
            self.assertEqual(rows["2"]["opening"]["source"], "4500.00")
            self.assertEqual(rows["2"]["closing"]["posted"], "3349.99")
            self.assertEqual(rows["4"]["closing"]["posted"], "-150.00")
            self.assertIsNone(rows["7"]["closing"]["source"])
            self.assertEqual(rows["7"]["closing"]["posted"], "0.00")
            (source,) = call("catalog")
            book = server.http(
                port, setup, "/books", dict(source=source["source"], name="Recovered")
            )["id"]
            writer = api.issue(dest, book, "write")
            base = "/books/" + book
        with server.serve(dest) as port:
            for number, route, value in [
                ("10", "receipts", "1500"),
                ("13", "bill-payments", "150"),
            ]:
                state = server.http(port, writer, base)
                bank = next(
                    a["id"] for a in state["accounts"] if a["name"] == "Checking"
                )
                doc = next(a for a in state["acts"] if a["num"] == number)
                if number == "10":
                    self.assertEqual(
                        server.http(
                            port, writer, base + "/invoices/" + str(doc["id"]) + "/pdf"
                        ),
                        PDF,
                    )
                body = dict(
                    request="settle-restored-" + number,
                    version=state["company"]["version"],
                    day=state["today"],
                    bank=bank,
                    contact=doc["contact"],
                    amount=value,
                    allocations=[dict(id=doc["id"], amount=value)],
                )
                for _ in range(2):
                    server.http(port, writer, base + "/" + route, body)
        with server.serve(dest) as port:
            self.assertEqual(server.http(port, writer, base + "/check")["entries"], 7)
            final = server.http(port, writer, base)
            self.assertEqual(final["reports"]["cash"]["closing"], 405001)
            custom = {
                x["label"]: x["value"]
                for item in final["contacts"] + [a["detail"] for a in final["acts"]]
                for x in item.get("custom", {}).values()
            }
            self.assertEqual(
                custom,
                {
                    "Preferred": "false",
                    "Project phase": "0",
                    "Customer code": "000043",
                    "PO reference": "P-012",
                },
            )
            self.assertEqual(len(final["customFields"]), 4)
            due = {a["num"]: a["balance"] for a in final["acts"]}
            self.assertEqual([due[n] for n in ("10", "11", "13")], [0, 184999, 0])
            verified = call("download/" + token)
        with (
            zipfile.ZipFile(io.BytesIO(raw)) as old,
            zipfile.ZipFile(io.BytesIO(verified)) as new,
        ):
            self.assertEqual(old.read("manifest.json"), new.read("manifest.json"))
            originals = [n for n in old.namelist() if n.startswith("capture/")]
            self.assertEqual(receipt["verifiedFiles"], len(originals))
            self.assertIn(b"A-001", new.read("Browse/Custom fields/values.jsonl"))
            for name in originals:
                self.assertEqual(old.read(name), new.read(name))
            self.assertIn(b"Browse/Balances/index.html", new.read("Start here.html"))
            self.assertIn(b"3349.99", new.read("Browse/Balances/index.html"))
            self.assertEqual(
                json.loads(new.read("receipt.json"))["workspaceVerification"][
                    "balanceProof"
                ],
                proof,
            )
        with closing(archive.connect(self.root / "offline.sqlite")) as db:
            portable.import_zip(db, io.BytesIO(verified), key)
            self.assertIsNone(import_review.checked_receipt(db, key))
            self.assertEqual(
                import_review.verify_workspace(db, key, self.root / "recheck")[
                    "balanceProof"
                ],
                proof,
            )
        self.evidence = (
            verified,
            dict(
                synthetic=True,
                capture=key,
                unchangedFiles=len(originals),
                initialEntries=proof["transactions"],
                archivedFields=receipt["customFields"]["values"],
                bookFields=custom,
                finalEntries=len(final["acts"]),
                paymentRequests=4,
                closingCashCents=final["reports"]["cash"]["closing"],
                remainingCents={n: due[n] for n in ("10", "11", "13")},
                balanceProof=proof,
            ),
        )
