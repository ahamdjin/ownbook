"""End-to-end regressions with synthetic companies only."""

import sqlite3
from datetime import date, timedelta
from unittest import TestCase

import bankfiles
import operations as o
from tests import test_operations as base
import workflows as w


class ExtendedWorkflows(TestCase):
    setUp = base.Workflows.setUp
    accounts = base.Workflows.accounts
    view = base.Workflows.view
    save = base.Workflows.save
    pay = base.Workflows.pay
    item = base.Workflows.item
    balances = base.Workflows.balances

    def entry(self, i):
        return next(a for a in self.view()["acts"] if a["id"] == i)

    def correct(self, i, mode="Void"):
        return self.save("correct", id=i, mode=mode, day=self.today, reason="Duplicate")

    def test_future_bank_item_cannot_be_cleared(self):
        from unittest.mock import patch
        ident = self.item("Sale", "25")
        # Simulate an imported future row without bypassing manual date validation.
        with patch.object(w, "date", wraps=date) as clock:
            clock.today.return_value = date.today() - timedelta(days=1)
            with self.assertRaisesRegex(ValueError, "Future bank entries"):
                self.save("mark", bank=self.bank, id=ident)
        self.assertFalse(self.entry(ident).get("marked"))

    def test_prior_year_tax_reversal_preserves_reports(self):
        old = f"{date.today().year - 1}-12-31"
        i = self.item("Invoice", "10.15", day=old, taxRate="8.25")
        self.assertEqual(self.entry(i)["total"], 1099)
        self.assertEqual(self.view()["reports"]["bs"]["Liabilities"], 84)
        self.assertEqual(self.view()["reports"]["pl"].get("Income", 0), 0)
        self.correct(i, "Reverse")
        self.assertEqual(
            o.snapshot(self.path, old, old)["reports"]["bs"]["Assets"], 1099
        )
        self.assertEqual(self.view()["reports"]["bs"]["Assets"], 0)
        with self.assertRaises(ValueError):
            self.correct(i)
        self.assertEqual(o.check(self.path)["entries"], 2)

    def test_reversal_unapplies_split_native_payment(self):
        i = self.item("Invoice", "10")
        j = self.item("Invoice", "8")
        r = self.pay("Receipt", "12", [(i, "10"), (j, "2")])
        reason = self.entry(i)["correctionBlock"]
        self.assertEqual(reason, "Reverse the linked payments first")
        self.assertEqual(self.entry(r)["correctionBlock"], "")
        with self.assertRaises(ValueError) as error:
            self.correct(i)
        self.assertEqual(str(error.exception), reason)
        self.correct(r)
        self.assertTrue(self.entry(r)["correctionBlock"])
        self.assertEqual(self.entry(i)["correctionBlock"], "")
        self.assertEqual(self.balances()[i], 1000)
        self.assertEqual(self.balances()[j], 800)
        self.pay("Receipt", "18", [(i, "10"), (j, "8")])
        self.assertEqual(self.balances()[j], 0)
        o.check(self.path)

    def test_recoverable_tax_and_job(self):
        j = self.save("job", name="Printing", contact=self.vendor)
        with self.assertRaises(ValueError):
            self.item("Invoice", "10", job=j)
        i = self.item("Bill", "20", taxRate="5", job=j)
        self.assertEqual(self.entry(i)["detail"]["job"], j)
        self.assertEqual(self.view()["reports"]["bs"]["Assets"], 100)
        self.assertEqual(self.view()["reports"]["pl"]["Expenses"], 2000)
        self.pay("Payment", "21", [(i, "21")])
        o.check(self.path)

    def test_reopen_only_latest(self):
        old = str(date.today() - timedelta(days=1))
        i = self.item("Sale", "18", day=old)
        self.save("mark", id=i, bank=self.bank)
        self.assertIn(self.bank, self.entry(i)["marked"])
        first = self.save(
            "reconcile", day=old, closing="18", bank=self.bank, selected=[i]
        )
        with self.assertRaises(ValueError):
            self.correct(i)
        last = self.save(
            "reconcile", day=self.today, closing="18", bank=self.bank, selected=[]
        )
        with self.assertRaises(ValueError):
            self.save("reopen", id=first, reason="Change")
        for k in [last, first]:
            self.save("reopen", id=k, reason="Change")
        self.correct(i)
        self.assertEqual(self.view()["reports"]["cash"]["closing"], 0)
        o.check(self.path)

    def test_budget_isolated_and_non_posting(self):
        k = str(self.ids["Rent"])
        self.save("budget", month="2025-10", amounts={k: "400"}, throughYear=True)
        self.save("budget", month="2025-11", amounts={k: "200"})
        self.assertEqual(
            {b["month"]: b["amount"] for b in self.view()["budgets"]},
            {"2025-10": 40000, "2025-11": 20000, "2025-12": 40000},
        )
        self.assertFalse(self.view()["acts"])
        with self.assertRaises(ValueError):
            self.save("budget", month="2025-11", amounts={str(self.bank): "10"})

    def test_recurring_schedule_tax_and_edit(self):
        d = str(date.today() - timedelta(days=14))
        self.item("Invoice", "10", day=d, taxRate="9", frequency="Weekly")
        self.assertEqual(self.view()["schedules"][0]["total"], 1090)
        self.save("schedule", id=1, frequency="Biweekly", day=self.today)
        i = self.save("run", id=1)
        self.assertEqual(self.entry(i)["total"], 1090)
        self.assertEqual(
            self.view()["schedules"][0]["next_day"],
            str(date.today() + timedelta(days=14)),
        )
        o.check(self.path)

    def bankfile(self, body, fmt="ISO"):
        p = {"body": body, "bank": self.bank, "format": fmt}
        return p, bankfiles.preview(self.path, p)

    def test_bank_preview_and_commit_reject_the_same_conflicts(self):
        good = f"Date,Description,Amount,Debit,Credit,Currency Code\n{self.today},Rent,-14,14,,USD"
        request, rows = self.bankfile(good)
        self.assertEqual(rows[0]["amount"], -1400)
        choices = [{"fingerprint": rows[0]["fingerprint"], "account": self.ids["Rent"]}]
        for body in (
            good.replace("-14,14", "17,14"),
            good.replace("14,,USD", "14,7,USD"),
            good.replace("USD", "EUR"),
            good.replace("Amount,Debit", "Amount, Amount "),
            good.replace("Amount,Debit", "Amount,Amount"),
            "!Type:Bank\nD20260103\nT-10\nD20260104\nT25\n^",
            "!Type:Bank\nD20260103\nT-10\nU10\n^",
            "<OFX><CURDEF>USD<STMTTRN><DTPOSTED>20260103<TRNAMT>10<TRNAMT>25<FITID>X<MEMO>Fee</STMTTRN></OFX>",
        ):
            with self.subTest(body=body):
                bad = dict(request, body=body)
                with self.assertRaisesRegex(ValueError, "Bank record"):
                    bankfiles.preview(self.path, bad)
                with self.assertRaisesRegex(ValueError, "Bank record"):
                    self.save("import", **bad, choices=choices)
        self.assertFalse(self.view()["acts"])
        self.assertEqual(self.save("import", **request, choices=choices), 1)
        self.assertEqual(self.view()["reports"]["cash"]["closing"], -1400)
        o.check(self.path)

    def test_bank_import_match_and_repeat(self):
        i = self.item("Expense", "20")
        p, rows = self.bankfile(
            f"Date,Description,Amount\n{self.today},Rent,-20\n{self.today},Deposit,12.34"
        )
        self.assertEqual(rows[0]["matches"], [i])
        c = [
            {"fingerprint": rows[0]["fingerprint"], "match": i},
            {
                "fingerprint": rows[1]["fingerprint"],
                "account": self.ids["Service revenue"],
            },
        ]
        self.assertEqual(self.save("import", **p, choices=c), 2)
        self.assertEqual(len(self.view()["acts"]), 2)
        self.assertEqual(self.entry(i)["bankDescriptions"][str(p["bank"])], "Rent")
        self.assertTrue(all(r["existing"] for r in bankfiles.preview(self.path, p)))
        with self.assertRaises(ValueError):
            self.save("import", **p, choices=c)
        self.assertEqual(self.view()["reports"]["cash"]["closing"], -766)
        o.check(self.path)

    def test_corrections_keep_bank_identity_and_description(self):
        for mode, amount in (("Reverse", 20), ("Void", 30)):
            with self.subTest(mode=mode):
                p, rows = self.bankfile(
                    f"Date,Description,Amount,Transaction ID\n{self.today},Rent,-{amount},{mode}"
                )
                choice = {"fingerprint": rows[0]["fingerprint"]}
                if mode == "Reverse":
                    choice["match"] = self.item("Expense", str(amount))
                else:
                    choice["account"] = self.ids["Rent"]
                self.save("import", **p, choices=[choice])
                ident = bankfiles.preview(self.path, p)[0]["existing"]
                self.correct(ident, mode)
                self.assertEqual(bankfiles.preview(self.path, p)[0]["existing"], ident)
                self.assertEqual(self.entry(ident)["bankDescriptions"][str(self.bank)], "Rent")
                with self.assertRaisesRegex(ValueError, "previously"):
                    self.save("import", **p, choices=[dict(choice, distinct=True)])
                with self.assertRaisesRegex(ValueError, "previous bank ID"):
                    bankfiles.preview(self.path, dict(p, body=p["body"].replace(f"-{amount}", "-45")))
                o.check(self.path)

    def test_import_rollback_and_duplicate_candidates(self):
        self.item("Expense", "20")
        p, rows = self.bankfile(
            f"Date,Description,Debit,Credit\n{self.today},Taxi,8,\n{self.today},Rent,20,"
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.save(
                "import",
                **p,
                choices=[
                    {"fingerprint": r["fingerprint"], "account": self.ids["Rent"]}
                    for r in rows
                ],
            )
        self.assertEqual(len(self.view()["acts"]), 1)
        self.assertFalse(any(r["existing"] for r in bankfiles.preview(self.path, p)))

    def test_qif_ofx_and_ambiguous_dates(self):
        _, rows = self.bankfile("!Type:Bank\nD12/31/2024\nT-1,200.00\nPShop\n^", "MDY")
        self.assertEqual(rows[0]["amount"], -120000)
        ofx = "<OFX><CURDEF>USD<BANKTRANLIST><STMTTRN><DTPOSTED>20240201120000<TRNAMT>12.000<FITID>abc<MEMO>Fee</STMTTRN></BANKTRANLIST></OFX>"
        _, rows = self.bankfile(ofx)
        self.assertEqual((rows[0]["day"], rows[0]["amount"]), ("2024-02-01", 1200))
        with self.assertRaises(ValueError):
            self.bankfile(ofx.replace("USD", "GBP"))
        with self.assertRaises(ValueError):
            self.bankfile("Date,Description,Amount\n01/02/2025,Setup,1.10")
        with self.assertRaises(ValueError):
            self.bankfile("!Type:Bank\nD12/31/2024\nT-1200\nSAccount\n^", "MDY")

    def test_loan_schedule_interest_and_final_cent(self):
        p = {
            "day": "2023-01-01",
            "first": "2023-01-31",
            "principal": "1000",
            "months": 12,
            "rate": "6",
            "name": "Studio",
            "bank": self.bank,
        }
        rows = w.amortize(p)
        self.assertEqual(
            [r["day"] for r in rows[:3]], ["2023-01-31", "2023-02-28", "2023-03-31"]
        )
        self.assertEqual(sum(r["principal"] for r in rows), 100000)
        self.assertEqual(rows[0]["interest"], 500)
        i = self.save("loan", **p)
        with self.assertRaises(ValueError):
            self.save("instalment", id=i, n=2)
        for r in rows:
            self.save("instalment", id=i, n=r["n"])
        self.assertEqual(self.view()["reports"]["bs"]["Liabilities"], 0)
        self.assertEqual(
            self.view()["reports"]["cash"]["closing"], -sum(r["interest"] for r in rows)
        )
        o.check(self.path)
        self.assertEqual(sum(r["interest"] for r in w.amortize(dict(p, rate=0))), 0)

    def test_portfolio_average_cost_and_block_short_sale(self):
        p = {"kind": "Security", "symbol": "ABC", "bank": self.bank, "day": self.today}
        self.save("trade", **p, units="2", price="10", side="Buy")
        self.save("trade", **p, units="3", price="20", side="Buy")
        self.save("trade", **p, units="1.5", price="18", side="Sell")
        self.save("quote", id=1, price="21", day=self.today)
        h = self.view()["holdings"][0]
        self.assertEqual((h["cost"], h["value"], h["gain"]), (5600, 7350, 300))
        with self.assertRaises(ValueError):
            self.save("trade", **p, units="4", price="17", side="Sell")
        with self.assertRaises(ValueError):
            self.item("Expense", "8", items=[{"account": h["account"], "amount": "8"}])
        o.check(self.path)

    def test_currency_rounding_per_trade_and_average_cost(self):
        trade = dict(kind="Currency", symbol="EUR", bank=self.bank, day=self.today)
        for _ in range(2):
            self.save("trade", **trade, units="1", price="1.005", side="Buy")
        self.assertEqual(self.view()["reports"]["cash"]["closing"], -202)
        self.save("trade", **trade, units="98", price="1.11", side="Buy")
        self.save("quote", id=1, price="1.20", day=self.today)
        self.assertEqual(self.view()["reports"]["cash"]["closing"], -11080)
        self.save("trade", **trade, units="40", price="1.25", side="Sell")
        state = self.view()
        holding, = state["holdings"]
        self.assertEqual((holding["cost"], holding["value"], holding["gain"]), (6648, 7500, 568))
        self.assertEqual(state["reports"]["cash"]["closing"], -6080)
        o.check(self.path)

    def test_currency_trade_gains(self):
        p = {"kind": "Currency", "symbol": "EUR", "bank": self.bank, "day": self.today}
        self.save("trade", **p, units="50", price="1.15", side="Buy")
        self.save("trade", **p, units="50", price="1.1", side="Sell")
        self.assertEqual(self.view()["holdings"][0]["gain"], -250)
        self.assertEqual(self.view()["reports"]["cash"]["closing"], -250)
        o.check(self.path)

    def test_foreign_invoice_bill_partial_and_unwind(self):
        for kind, sign in [("Invoice", 1), ("Bill", -1)]:
            i = self.item(kind, "200", currency="EUR", rate="1.05")
            with self.assertRaises(ValueError):
                self.pay(
                    "Receipt" if kind == "Invoice" else "Payment", "210", [(i, "210")]
                )
            p = {"id": i, "bank": self.bank, "day": self.today}
            j = self.save("settle", **p, units="80", rate="1.10")
            self.assertEqual(self.entry(j)["detail"]["fxGain"], 400 * sign)
            self.assertEqual(self.entry(i)["foreignRemaining"], 12000)
            self.assertEqual(self.entry(i)["balance"], 12600)
            k = self.save("settle", **p, units="120", rate="1.03")
            self.assertEqual(self.entry(i)["balance"], 0)
            self.correct(k)
            self.assertEqual(self.entry(i)["foreignRemaining"], 12000)
            o.check(self.path)

    def test_old_workspace_without_extensions(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.sqlite"
            o.book.write_book(path, "old", {"company": "Earlier"}, o.DEFAULTS, {})
            db = sqlite3.connect(path)
            db.executescript(o.SCHEMA)
            db.execute("INSERT INTO company VALUES ('Earlier',0,NULL,0)")
            db.commit()
            db.close()
            before = path.read_bytes()
            self.assertEqual(o.snapshot(path)["holdings"], [])
            self.assertEqual(before, path.read_bytes())
            o.mutate(
                path,
                {
                    "op": "contact",
                    "kind": "Vendor",
                    "name": "First",
                    "request": "test",
                    "version": 0,
                },
            )
            self.assertEqual(o.snapshot(path)["contacts"][0]["name"], "First")

    def test_changed_bank_id_is_not_silently_skipped(self):
        body = (
            f"Date,Description,Amount,Transaction ID\n{self.today},Supplies,-32.19,T19"
        )
        p, rows = self.bankfile(body)
        self.save(
            "import",
            **p,
            choices=[
                {"fingerprint": rows[0]["fingerprint"], "account": self.ids["Supplies"]}
            ],
        )
        with self.assertRaisesRegex(ValueError, "previous bank ID"):
            self.bankfile(body.replace("32.19", "42.19"))

    def test_reversed_equipment_payment_in_prior_year(self):
        d = f"{date.today().year - 1}-12-12"
        i = self.item(
            "Bill",
            "600",
            day=d,
            items=[{"account": self.ids["Equipment"], "amount": "600"}],
        )
        j = self.save(
            "post",
            kind="Payment",
            amount="600",
            day=d,
            bank=self.bank,
            contact=self.vendor,
            allocations=[{"id": i, "amount": "600"}],
        )
        self.correct(j, "Reverse")
        self.assertEqual(
            o.snapshot(self.path, d, d)["reports"]["cash"]["investing"], -60000
        )
        self.assertEqual(self.view()["reports"]["cash"]["investing"], 60000)
        o.check(self.path)

    def test_void_and_reversal_have_distinct_cash_history(self):
        from ledger_views import transaction_columns
        self.correct(self.item("Sale", "20"))
        self.correct(self.item("Expense", "7.25"))
        self.assertFalse(self.view()["trend"])
        self.correct(self.item("Sale", "15"), "Reverse")
        self.item("Expense", "5")
        book = self.view()
        month = self.today[:7]
        self.assertEqual(book["trend"][month], dict(inflow=1500, outflow=2000))
        self.assertEqual(book["reports"]["months"][month], book["trend"][month])
        self.assertEqual(sum(row["cashDelta"] for row in book["acts"]), -500)
        for row in book["acts"]:
            cols = transaction_columns(row, {self.bank}, self.today)
            amount = cols["moneyIn"] or cols["moneyOut"]
            self.assertEqual(int(amount["amountMicros"]) if amount else 0, row["cashDelta"] * 10000)
        o.check(self.path)

    def test_void_pair_excluded_from_statement(self):
        i = self.item("Sale", "20")
        self.correct(i)
        with self.assertRaises(ValueError):
            self.save(
                "reconcile", bank=self.bank, closing="20", day=self.today, selected=[i]
            )

    def test_cross_file_match_and_decimal_separator(self):
        body = f"Date,Description,Amount,Transaction ID\n{self.today},Rent,-10,fromA"
        p, rows = self.bankfile(body)
        self.save(
            "import",
            **p,
            choices=[
                {"fingerprint": rows[0]["fingerprint"], "account": self.ids["Rent"]}
            ],
        )
        p, rows = self.bankfile(body.replace("fromA", "fromB"))
        self.assertTrue(rows[0]["linked"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.save(
                "import",
                **p,
                choices=[
                    {"fingerprint": rows[0]["fingerprint"], "account": self.ids["Rent"]}
                ],
            )
        with self.assertRaisesRegex(ValueError, "separator"):
            self.bankfile(body.replace("-10", '"10,55"'))
