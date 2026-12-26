"""Capture a payment batch with an extra receipt, direct funds and a processing fee."""

import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import import_review
import operations
import portable
import qbo_backup as b
import qbo_migration as q
from tests.test_qbo_backup import START, END, FILE, Source


def linked(kind, uid, amount):
    return dict(Amount=amount, LinkedTxn=[dict(TxnType=kind, TxnId=uid, TxnLineId="0")])


def direct(account, amount, description):
    return dict(
        Amount=amount,
        Description=description,
        DetailType="DepositLineDetail",
        DepositLineDetail=dict(AccountRef=dict(value=account)),
    )


class Batch(Source):
    def __init__(self):
        super().__init__()
        self.rows["Account"].extend(
            [
                dict(
                    Id="8",
                    Name="Payments to deposit",
                    AccountType="Other Current Asset",
                    AccountSubType="UndepositedFunds",
                ),
                dict(Id="9", Name="Processing fees", AccountType="Expense"),
            ]
        )
        self.rows["Payment"][0]["DepositToAccountRef"] = {"value": "8"}
        self.rows["SalesReceipt"] = [
            dict(
                Id="15",
                TxnDate="2026-02-02",
                DocNumber="S1",
                TotalAmt=100,
                DepositToAccountRef={"value": "8"},
                CustomerRef={"value": "B"},
            )
        ]
        self.rows["Deposit"] = [
            dict(
                Id="16",
                TxnDate="2026-02-03",
                TotalAmt=3590.01,
                DepositToAccountRef={"value": "1"},
                Line=[
                    linked("Payment", "12", 3500.01),
                    linked("SalesReceipt", "15", 100),
                    direct("3", 20, "Counter sale"),
                    direct("9", -30, "Card processing fee"),
                ],
            )
        ]
        self.closing.update({"1": "2790.01", "3": "-6970", "9": "30"})
        for report in self.reports.values():
            for r in report["Rows"]["Row"]:
                cells = r["ColData"]
                if cells[1]["id"] == "12" and cells[4]["id"] == "1":
                    cells[4]["id"] = "8"
        self.add("15", "Sales Receipt", "2026-02-02", "S1", [("8", 100), ("3", -100)])
        self.add(
            "16",
            "Deposit",
            "2026-02-03",
            "",
            [("1", 3590.01), ("8", -3500.01), ("8", -100), ("3", -20), ("9", 30)],
        )

    def add(self, uid, kind, day, ref, postings):
        for report in self.reports.values():
            for account, amount in postings:
                cells = [
                    dict(value=day),
                    dict(id=uid, value=kind),
                    dict(value=ref),
                    dict(value=""),
                    dict(id=account, value="Account"),
                    dict(value=str(max(0, amount))),
                    dict(value=str(max(0, -amount))),
                    dict(value=""),
                ]
                report["Rows"]["Row"].append(dict(type="Data", ColData=cells))


class Deposits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.src = Batch()
        self.enterContext(patch.object(b, "connection", return_value=self.src))

    def save(self):
        return b.backup(self.db, "123", "sandbox", START, END, self.root / "unused")[0]

    def test_batch_restore(self):
        key = self.save()
        result = import_review.verify_workspace(self.db, key, self.root)
        self.assertEqual(result["journals"], 7)
        self.assertEqual(
            result["deposits"],
            dict(count=1, linked=2, net="3590.01", deductions="30.00"),
        )
        self.assertEqual(result["open_invoices_usd"], "3349.99")
        out = io.BytesIO()
        portable.write_zip(self.db, key, out)
        with zipfile.ZipFile(out) as bundle:
            receipt = json.loads(bundle.read("receipt.json"))["workspaceVerification"]
            self.assertEqual(receipt["deposits"]["16"]["parts"][0]["sourceId"], "12")
        with closing(archive.connect(self.root / "restored.sqlite")) as restored:
            portable.import_zip(restored, out, key)
            summary = import_review.verify_workspace(restored, key, self.root / "stage")
            snapshot = summary["snapshot"]
            controls, _ = archive.read(restored, snapshot)
            book = operations.initialize(
                self.root,
                "Batch test",
                source=(restored, snapshot, controls["qbo"]["roles"]),
            )
        path = self.root / (book + ".sqlite")
        state = operations.snapshot(path, START, END)
        acts = {a["num"]: a for a in state["acts"]}
        self.assertEqual(len(acts), 7)
        self.assertEqual(acts["16"]["total"], 359001)
        self.assertEqual(
            [a["id"] for a in acts["16"]["depositLinks"]],
            [acts["12"]["id"], acts["15"]["id"]],
        )
        self.assertEqual(
            acts["12"]["depositLinks"], [dict(id=acts["16"]["id"], amount=350001)]
        )
        self.assertEqual(len(acts["12"]["links"]), 2)
        self.assertEqual(acts["12"]["balance"], 0)
        self.assertEqual(state["reports"]["cash"]["closing"], 279001)
        with closing(sqlite3.connect(path)) as local, local:
            local.execute(
                "UPDATE activity SET detail=json_set(detail,'$.deposit.amount','99.00') WHERE id=?",
                (acts["16"]["id"],),
            )
        with self.assertRaisesRegex(ValueError, "net amount"):
            operations.check(path)

    def test_wrong_net(self):
        self.src.rows["Deposit"][0]["TotalAmt"] = 3620.01
        key = self.save()
        with self.assertRaisesRegex(ValueError, "net amount"):
            q.convert(self.db, key)
        portable.write_zip(self.db, key, io.BytesIO())
        self.assertIsNone(import_review.checked_receipt(self.db, key))

    def test_wrong_fee_account(self):
        self.src.rows["Deposit"][0]["Line"][3] = direct("5", -30, "Fee")
        with self.assertRaisesRegex(ValueError, "disagrees with the ledger"):
            q.convert(self.db, self.save())

    def test_wrong_source(self):
        self.src.rows["Deposit"][0]["Line"][1] = linked("Payment", "12", 100)
        with self.assertRaisesRegex(ValueError, "undeposited funds"):
            q.convert(self.db, self.save())

    def test_no_double_link(self):
        self.src.rows["Deposit"][0]["Line"].append(linked("Payment", "12", 3500.01))
        with self.assertRaisesRegex(ValueError, "more than one deposit"):
            q.convert(self.db, self.save())

    def test_missing_source(self):
        self.src.rows["Deposit"][0]["Line"][1] = linked("Payment", "99", 100)
        with self.assertRaisesRegex(ValueError, "funding transaction"):
            q.convert(self.db, self.save())
