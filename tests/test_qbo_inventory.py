"""Offline mixed-company capture including item costs, inventory adjustments and returns."""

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
import operations
import portable
import qbo_backup as b
import qbo_migration as q
from tests.test_qbo_backup import ENV, FILE, START, END, Source, response


class StockSource(Source):
    def __init__(self):
        super().__init__()
        self.rows["Account"].extend(
            [
                dict(
                    Id="8",
                    Name="Stock",
                    AccountType="Other Current Asset",
                    AccountSubType="Inventory",
                ),
                dict(Id="9", Name="Cost of sales", AccountType="Cost of Goods Sold"),
                dict(
                    Id="20",
                    Name="Opening equity",
                    AccountType="Equity",
                    AccountSubType="OpeningBalanceEquity",
                ),
                dict(Id="21", Name="Shrinkage", AccountType="Expense"),
            ]
        )
        self.rows["Item"].append(
            dict(
                Id="70",
                Name="Brass handles",
                Type="Inventory",
                AssetAccountRef={"value": "8"},
                ExpenseAccountRef={"value": "9"},
                IncomeAccountRef={"value": "3"},
            )
        )

        def line(amount):
            return dict(
                Amount=amount,
                DetailType="SalesItemLineDetail",
                SalesItemLineDetail=dict(
                    Qty=1,
                    UnitPrice=amount,
                    ItemRef=dict(value="70", name="Brass handles"),
                ),
            )

        self.rows["Invoice"][0]["Line"] = [line(4500)]
        self.adjustment = dict(
            Id="51",
            DocNumber="ADJ",
            TxnDate="2026-01-18",
            AdjustAccountRef=dict(value="21"),
            Line=[
                dict(
                    ItemAdjustmentLineDetail=dict(QtyDiff=-2, ItemRef=dict(value="70"))
                )
            ],
        )
        self.closing.update(
            {
                "1": "2780.01",
                "3": "-6930",
                "8": "654",
                "9": "332",
                "20": "-1000",
                "21": "14",
            }
        )
        self.add(
            "50",
            "Inventory Starting Value",
            "START",
            "2026-01-15",
            [("8", 1000), ("20", -1000)],
        )
        self.add(
            "51", "Inventory Qty Adjust", "ADJ", "2026-01-18", [("21", 14), ("8", -14)]
        )
        self.add("10", "Invoice", "I1", "2026-02-02", [("9", 300), ("8", -300)])
        for key, kind, display, amount, cost in [
            ("52", "SalesReceipt", "Sales Receipt", 100, 40),
            ("53", "RefundReceipt", "Refund Receipt", -20, -8),
        ]:
            self.rows[kind] = [
                dict(
                    Id=key,
                    TxnDate="2026-02-19",
                    DocNumber="D" + key,
                    TotalAmt=abs(amount),
                    Line=[line(abs(amount))],
                    CustomerRef=dict(value="A"),
                )
            ]
            self.add(
                key,
                display,
                "D" + key,
                "2026-02-19",
                [("1", amount), ("3", -amount), ("9", cost), ("8", -cost)],
            )

    def add(self, uid, kind, ref, day, entries):
        for report in self.reports.values():
            for account, value in entries:
                cells = [
                    dict(value=day),
                    dict(value=kind, id=uid),
                    dict(value=ref),
                    dict(value=""),
                    dict(value="Account", id=account),
                    dict(value=str(max(0, value))),
                    dict(value=str(max(0, -value))),
                    dict(value=""),
                ]
                report["Rows"]["Row"].append(dict(type="Data", ColData=cells))

    def __call__(self, path, params, accept="application/json"):
        if path == "inventoryadjustment/51":
            return response(dict(InventoryAdjustment=self.adjustment))
        return super().__call__(path, params, accept)


class StockTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.src = StockSource()
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(b, "connection", return_value=self.src))

    def save(self):
        return b.backup(self.db, "123", "sandbox", START, END, self.root / "unused")[0]

    def test_valuation_and_open_amounts(self):
        key = self.save()
        r = import_review.verify_workspace(self.db, key, self.root)
        self.assertEqual(r["journals"], 9)
        self.assertEqual(r["open_invoices_usd"], "3349.99")
        out = io.BytesIO()
        portable.write_zip(self.db, key, out)
        with zipfile.ZipFile(out) as z:
            checked = json.loads(z.read("receipt.json"))["workspaceVerification"]
            self.assertEqual(checked["inventory"]["sales"]["10"]["cost"], "300.00")
            self.assertEqual(
                checked["inventory"]["movements"]["51"]["change"], "-14.00"
            )
            self.assertTrue(checked["inventory"]["movements"]["50"]["reportOnly"])
        new = self.enterContext(closing(archive.connect(self.root / "restored.sqlite")))
        out.seek(0)
        portable.import_zip(new, out, key)
        report = q.migrate(new, key, self.root / "fresh.sqlite")
        controls, _ = archive.read(new, report["snapshot"])
        uid = operations.initialize(
            self.root,
            "Stock test",
            source=(new, report["snapshot"], controls["qbo"]["roles"]),
        )
        path = self.root / (uid + ".sqlite")
        self.assertEqual(operations.check(path)["entries"], 9)
        state = operations.snapshot(path, START, END)
        acts = {r["num"]: r for r in state["acts"]}
        self.assertEqual(acts["10"]["balance"], 150000)
        self.assertEqual(acts["10"]["total"], 450000)
        self.assertEqual(acts["52"]["total"], 10000)
        self.assertEqual(acts["53"]["total"], 2000)
        # Imported face amounts stay unsigned. Both user-facing projections
        # must agree with the actual refund and stock movement.
        import ledger_views

        native = ledger_views.project(uid, state)["transactions"]
        for key, expected in (("50", 100000), ("51", -1400), ("52", 10000), ("53", -2000)):
            row = acts[key]
            self.assertEqual(row.get("displayTotal", row["total"]), expected)
            entry = next(r for r in native if r["name"] == operations.document_number(row))
            self.assertEqual(entry["amount"], ledger_views.money(expected))
        self.assertEqual(
            acts["51"]["detail"]["sourceLines"][0]["ItemAdjustmentLineDetail"][
                "QtyDiff"
            ],
            -2,
        )
        self.assertEqual(state["reports"]["cash"]["closing"], 278001)
        self.assertEqual(controls["movement"]["Stock"], "654.00")
        self.assertEqual(controls["movement"]["Cost of sales"], "332.00")
        bank = next(r["id"] for r in state["accounts"] if r["name"] == "Checking")
        for version, (kind, number, amount) in enumerate(
            [("Receipt", "10", "1500"), ("Payment", "13", "150")]
        ):
            payload = dict(
                request="stock-settle-" + number,
                version=version,
                op="post",
                kind=kind,
                day="2026-03-20",
                contact=acts[number]["contact"],
                bank=bank,
                amount=amount,
                allocations=[dict(id=acts[number]["id"], amount=amount)],
            )
            operations.mutate(path, payload)
            operations.mutate(path, payload)
        self.assertEqual(operations.check(path)["entries"], 11)
        reopened = operations.snapshot(path, START, END)
        self.assertEqual(reopened["reports"]["cash"]["closing"], 413001)
        self.assertEqual(
            [a["balance"] for a in reopened["acts"] if a["num"] in ("10", "13")], [0, 0]
        )

    def test_adjustment_party_or_item_mismatch(self):
        self.src.adjustment["AdjustAccountRef"]["value"] = "9"
        self.assertRaisesRegex(
            ValueError, "Adjustment does not match", q.convert, self.db, self.save()
        )

    def test_unrelated_debits_not_inventory_cost(self):
        self.src.rows["Item"][-1]["ExpenseAccountRef"]["value"] = "5"
        self.assertRaisesRegex(
            ValueError, "cost of goods sold", q.convert, self.db, self.save()
        )

    def test_unknown_starting_value_account(self):
        self.src.rows["Account"][-2]["AccountSubType"] = "RetainedEarnings"
        self.assertRaisesRegex(
            ValueError, "starting value accounts", q.convert, self.db, self.save()
        )

    def test_unmatched_general_ledger(self):
        self.src.reports["GeneralLedger"]["Rows"]["Row"][-1]["ColData"][1]["value"] = (
            "Transfer"
        )
        self.assertRaisesRegex(
            ValueError, "Wrong general ledger", q.convert, self.db, self.save()
        )

    def test_no_detail(self):
        self.src.adjustment = {}
        self.assertRaisesRegex(
            ValueError,
            "Missing or conflicting inventory",
            q.convert,
            self.db,
            self.save(),
        )

    def test_earlier_inventory_date(self):
        self.src.rows["Item"][-1]["InvStartDate"] = "2026-01-15"
        self.src.opening = {"8": "986", "20": "-1000", "21": "14"}

        def get(path, params, accept="application/json"):
            if path == "reports/TrialBalance" and params["end_date"] < "2026-01-15":
                with patch.object(self.src, "opening", {}):
                    return self.src(path, params, accept)
            result = self.src(path, params, accept)
            if path in ("reports/JournalReport", "reports/GeneralLedger"):
                data = result.json()
                data["Rows"]["Row"] = [
                    r
                    for r in data["Rows"]["Row"]
                    if params["start_date"]
                    <= r["ColData"][0]["value"]
                    <= params["end_date"]
                ]
                return response(data)
            return result

        with patch.object(b, "connection", return_value=get):
            key, meta = b.backup(
                self.db, "123", "sandbox", "2026-02-01", END, self.root / "unused"
            )
        self.assertEqual(meta["historyFrom"], "2026-01-15")
        report = import_review.verify_workspace(self.db, key, self.root)
        self.assertEqual(report["history"]["transactions"], 2)
        self.assertEqual(report["journals"], 9)

    def test_default_columns_fallback(self):
        seen = []

        def get(path, params, accept="application/json"):
            if path == "reports/GeneralLedger":
                seen.append(params.get("columns"))
                if len(seen) == 1:
                    return response(
                        {
                            "Header": {},
                            "Columns": {"Column": [dict(ColType="tx_date")]},
                            "Rows": {"Row": [{}]},
                        }
                    )
            return self.src(path, params, accept)

        with patch.object(b, "connection", return_value=get):
            key = self.save()
        self.assertEqual(len(seen), 2)
        self.assertIn("subt_nat_amount", seen[0])
        self.assertNotIn("subt_nat_amount", seen[1])
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 9
        )
