"""Synthetic equivalents of report formats seen in the Intuit sandbox."""

import unittest

import qbo_inventory as stock
import qbo_migration as q


class ReportTests(unittest.TestCase):
    def test_sales_tax_payment_requires_both_reports_and_typed_accounts(self):
        lines = [
            ("a", "2026-01-01", "Sales Tax Payment", "liability", 3200, 0, "", "", ""),
            ("a", "2026-01-01", "Sales Tax Payment", "bank", 0, 3200, "", "", ""),
        ]
        entities = {
            "Account": {
                "bank": {"AccountType": "Bank"},
                "liability": {
                    "AccountType": "Other Current Liability",
                    "AccountSubType": "GlobalTaxPayable",
                },
            }
        }
        self.assertTrue(q.tax_payments(entities, lines, lines, {})["a"]["reportOnly"])
        with self.assertRaises(ValueError):
            q.tax_payments(entities, lines, lines[:1], {})
        entities["Account"]["liability"]["AccountSubType"] = "Other"
        with self.assertRaises(ValueError):
            q.tax_payments(entities, lines, lines, {})

    def test_discount_does_not_inflate_open_receivable(self):
        obj = {
            "TotalAmt": "90.00",
            "Line": [
                {
                    "Amount": "10.00",
                    "DetailType": "DiscountLineDetail",
                    "DiscountLineDetail": {"DiscountAccountRef": {"value": "d"}},
                }
            ],
        }
        lines = [
            ("1", "day", "Invoice", k, max(n, 0), max(-n, 0))
            for k, n in [("ar", 9000), ("d", 1000), ("rev", -10000)]
        ]
        proof = stock.split_sale(
            "1",
            "Invoice",
            obj,
            {},
            {"d": {"AccountType": "Income"}},
            {"ar": "Debtors", "d": "Discount", "rev": "Sales"},
            lines,
        )
        self.assertEqual(proof["cost"], "0.00")
        with self.assertRaises(ValueError):
            stock.verify_sale(
                "1", proof, [("Debtors", 9000), ("Other", 1000), ("Sales", -10000)]
            )

    def test_opening_inventory_requires_start_date(self):
        lines = [
            (
                "5",
                "2026-01-01",
                "Inventory Adjust",
                k,
                max(v, 0),
                max(-v, 0),
                "",
                "",
                "",
            )
            for k, v in [("stock", 1000), ("equity", -1000)]
        ]
        entities = {
            "Account": {
                "stock": dict(
                    AccountType="Other Current Asset", AccountSubType="Inventory"
                ),
                "equity": dict(
                    AccountType="Equity", AccountSubType="OpeningBalanceEquity"
                ),
            },
            "InventoryAdjustment": [],
            "Item": [
                dict(
                    Id="4",
                    Type="Inventory",
                    InvStartDate="2026-01-01",
                    AssetAccountRef=dict(value="stock"),
                )
            ],
        }
        self.assertTrue(stock.movements(entities, lines, lines, {})["5"]["reportOnly"])
        entities["Item"][0]["InvStartDate"] = "2026-01-02"
        with self.assertRaises(ValueError):
            stock.movements(entities, lines, lines, {})


class SafetyTests(unittest.TestCase):
    def test_only_an_identical_inactive_account_revision_matches_deletion(self):
        import json
        from preservation import changes

        account = dict(
            Id="7", Active=False, MetaData=dict(LastUpdatedTime="2026-10-01T00:00:00Z")
        )
        meta = dict(datasets={changes.NAME: dict(requested=["Account"])})
        files = {
            changes.FILE: json.dumps(
                dict(
                    Type="Account",
                    Id="7",
                    data=dict(Id="7", status="Deleted", MetaData=account["MetaData"]),
                )
            ).encode()
        }

        def blocks():
            files["account.jsonl"] = json.dumps(account).encode()
            return changes.compare(files, meta)["blocksImport"]

        self.assertFalse(blocks())
        account["Active"] = True
        self.assertTrue(blocks())
        account.update(
            Active=False, MetaData=dict(LastUpdatedTime="2026-09-30T00:00:00Z")
        )
        self.assertTrue(blocks())

    def test_native_batch_retry(self):
        from pathlib import Path
        from unittest.mock import patch
        import ledger_views

        rows = [dict(id=str(i)) for i in range(2 * ledger_views.CREATE_BATCH_SIZE + 20)]
        sent = []

        def batch(method, url, group):
            self.assertEqual(
                (method, url), ("POST", "rest/batch/transactions?fields=id")
            )
            sent.extend(group)
            return {"createTransactions": group}

        with (
            patch.object(ledger_views, "snapshot"),
            patch.object(ledger_views, "project", return_value={"transactions": rows}),
            patch.object(ledger_views, "existing", return_value={"0": rows[0]}),
            patch.object(ledger_views, "request", side_effect=batch) as call,
        ):
            self.assertEqual(ledger_views.sync(Path("test.sqlite")), len(rows) - 1)
            self.assertEqual(call.call_count, 3)
            self.assertEqual(sent, rows[1:])
