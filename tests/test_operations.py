import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import archive
import book
import operations as o
from tests import test_qbo as qbo
from tests.test_archive import C, J
from tests.test_book import ROLES


class Workflows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / (o.initialize(self.folder, "Example") + ".sqlite")
        self.today = date.today().isoformat()
        self.accounts()
        self.cust = self.save("contact", kind="Customer", name="Blue")
        self.vendor = self.save("contact", kind="Vendor", name="Red")

    def accounts(self):
        self.ids = {a["name"]: a["id"] for a in self.view()["accounts"]}
        self.bank = self.ids["Checking"]

    def view(self):
        return o.snapshot(self.path)

    def save(self, op, **p):
        return o.mutate(
            self.path,
            dict(
                op=op,
                request=uuid.uuid4().hex,
                version=self.view()["company"]["version"],
                **p,
            ),
        )

    def item(self, kind, amount, **p):
        sales = kind in ("Invoice", "Sale")
        payload = {
            "kind": kind,
            "day": self.today,
            "due": self.today,
            "bank": self.bank,
            "contact": self.cust if sales else self.vendor,
            "items": [
                {
                    "account": self.ids["Service revenue" if sales else "Supplies"],
                    "amount": amount,
                }
            ],
        }
        payload.update(p)
        return self.save("post", **payload)

    def pay(self, kind, amount, links, **p):
        return self.save(
            "post",
            kind=kind,
            day=self.today,
            bank=self.bank,
            contact=self.cust if kind == "Receipt" else self.vendor,
            amount=amount,
            allocations=[{"id": i, "amount": n} for i, n in links],
            **p,
        )

    def balances(self):
        return {a["id"]: a["balance"] for a in self.view()["acts"]}

    def test_unused_editor_rows_never_become_payment_or_journal_items(self):
        placeholder = [{"account": self.ids["Service revenue"], "amount": ""}]
        self.pay("Receipt", "100", [], items=placeholder)
        self.pay("Payment", "25", [], items=placeholder)
        self.save("post", kind="Journal", day=self.today, items=placeholder, lines=[
            {"account": self.bank, "debit": "7"},
            {"account": self.ids["Owner equity"], "credit": "7"},
        ])
        with book.readonly(self.path) as db:
            details = db.execute("SELECT id, detail FROM activity").fetchall()
        self.assertEqual(len(details), 3)
        for _, detail in details:
            self.assertEqual(json.loads(detail)["items"], [])
        # Previously saved rows should read cleanly without rewriting the book.
        db = sqlite3.connect(self.path)
        try:
            with db:
                for key, detail in details:
                    db.execute("UPDATE activity SET detail=? WHERE id=?",
                               (json.dumps(dict(json.loads(detail), items=placeholder)), key))
        finally:
            db.close()
        rows = self.view()["acts"]
        self.assertEqual(sorted(r["total"] for r in rows), [700, 2500, 10000])
        for row in rows:
            self.assertEqual(row["detail"]["items"], [])
            self.assertEqual(len(row["lines"]), 2)
        with book.readonly(self.path) as db:
            for (detail,) in db.execute("SELECT detail FROM activity"):
                self.assertEqual(json.loads(detail)["items"], placeholder)

    def test_cash_flow_includes_inactive_sections_in_serialized_reports(self):
        def cash():
            return json.loads(json.dumps(self.view()["reports"]["cash"]))

        self.assertEqual(cash(), dict(opening=0, operating=0, investing=0, financing=0, closing=0))
        self.item("Sale", "17.50")
        self.assertEqual(cash(), dict(opening=0, operating=1750, investing=0, financing=0, closing=1750))

    def test_report_dates_use_the_same_day_for_validation_and_filtering(self):
        self.item("Sale", "17.50")
        canonical = o.snapshot(self.path, self.today, self.today)["reports"]
        compact = self.today.replace("-", "")
        self.assertEqual(canonical["cash"]["operating"], 1750)
        self.assertEqual(o.snapshot(self.path, compact, compact)["reports"], canonical)
        with self.assertRaisesRegex(ValueError, "calendar date"):
            o.snapshot(self.path, self.today, "2026-W10-1")

    def test_document_edits_preserve_history_and_open_balances(self):
        for kind, who, account, payment in [
            ("Invoice", self.cust, "Service revenue", "Receipt"),
            ("Bill", self.vendor, "Supplies", "Payment"),
        ]:
            original = self.item(kind, "50", ref="R-100")
            def edit(key, amount):
                return self.save("editDocument", id=key, kind=kind, contact=who,
                                 day=self.today, due=self.today, ref="R-100",
                                 items=[dict(account=self.ids[account], amount=amount)])
            revised = edit(original, "65.25")
            latest = edit(revised, "60")
            by_id = {a["id"]: a for a in self.view()["acts"]}
            self.assertEqual(by_id[original]["replacedBy"], revised)
            self.assertEqual(by_id[latest]["detail"]["replaces"], revised)
            self.assertEqual([by_id[x]["balance"] for x in [original,revised,latest]], [0,0,6000])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                self.item(kind, "50", ref="R-100")
            self.pay(payment, "20", [(latest, "20")])
            with self.assertRaisesRegex(ValueError, "linked payments"):
                edit(latest, "15")
            self.assertEqual(self.balances()[latest], 4000)
        self.assertEqual(self.view()["reports"]["pl"]["Income"], 6000)
        self.assertEqual(self.view()["reports"]["pl"]["Expenses"], 6000)
        o.check(self.path)

    def test_bad_edit_rolls_back_the_offset(self):
        original = self.item("Invoice", "50", ref="A")
        self.item("Invoice", "60", ref="B")
        payload = dict(id=original, kind="Invoice", day=self.today, due=self.today,
                       contact=self.cust, items=[dict(account=self.ids["Service revenue"], amount="80")])
        before = self.view()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.save("editDocument", **payload, ref="B")
        with self.assertRaisesRegex(ValueError, "same invoice"):
            self.save("editDocument", **dict(payload, kind="Bill"))
        self.assertEqual(before["acts"], self.view()["acts"])
        self.assertEqual(before["company"], self.view()["company"])
        o.check(self.path)

    def test_one_payment_request_cannot_repeat_a_document(self):
        for kind, payment in (("Invoice", "Receipt"), ("Bill", "Payment")):
            with self.subTest(payment=payment):
                doc = self.item(kind, "120")
                before = self.view()
                with self.assertRaisesRegex(ValueError, "duplicate document"):
                    self.pay(payment, "40", [(doc, "20"), (str(doc), "20")])
                self.assertEqual(self.view(), before)

    def test_invalid_local_ids_cannot_redirect_money_or_corrections(self):
        doc = self.item("Invoice", "120")
        receipt = self.pay("Receipt", "40", [])
        before = self.view()
        for target in [True, doc + 0.7, 999999, None]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.save("apply", id=receipt, allocations=[{"id": target, "amount": "5"}])
        for op, payload in [
            ("apply", dict(id=receipt + 0.1, allocations=[{"id": doc, "amount": "5"}])),
            ("correct", dict(id=receipt + 0.2, mode="Void", reason="Wrong record")),
            ("post", dict(kind="Sale", bank=self.bank, day=self.today,
                          items=[dict(account=self.ids["Service revenue"] + 0.5, amount="40")])),
        ]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.save(op, **payload)
        self.assertEqual(self.view(), before)

    def test_partial_receipt_retry_preserves_one_application_and_two_moves(self):
        doc = self.item("Invoice", "120")
        command = dict(op="post", request=uuid.uuid4().hex,
                       version=self.view()["company"]["version"], kind="Receipt",
                       bank=self.bank, contact=self.cust, day=self.today, amount="40",
                       allocations=[dict(id=str(doc), amount="40")])
        receipt = o.mutate(self.path, command)
        self.assertEqual(o.mutate(self.path, command), receipt)
        with self.assertRaisesRegex(ValueError, "already been used"):
            o.mutate(self.path, dict(command, amount="50"))
        saved = self.view()
        self.assertEqual(self.balances(), {doc: 8000, receipt: 0})
        self.assertEqual(saved["reports"]["pl"]["Income"], 12000)
        self.assertEqual(saved["reports"]["cash"]["closing"], 4000)
        self.assertEqual(saved["company"]["version"], command["version"] + 1)
        with book.readonly(self.path) as db:
            self.assertEqual(db.execute("SELECT * FROM applied").fetchall(),
                             [(receipt, doc, 4000, self.today)])

    def test_split_receipts_and_advance(self):
        x = self.item("Invoice", "123.45")
        y = self.item("Invoice", "25")
        r = self.pay("Receipt", "150", [(x, "123.45"), (y, "20")])
        self.assertEqual(self.balances(), {x: 0, y: 500, r: 655})
        self.save("apply", id=r, allocations=[{"id": y, "amount": "5"}])
        self.assertEqual(self.balances(), {x: 0, y: 0, r: 155})
        with book.readonly(self.path) as db:
            self.assertEqual(
                db.execute("select count(*) from assignment").fetchone()[0], 3
            )
        report = self.view()["reports"]
        self.assertEqual(report["cash"]["closing"], 15000)
        self.assertEqual(report["pl"]["Income"], 14845)
        self.assertEqual(report["bs"]["Assets"], 14845)

    def test_bill_payment_and_expense(self):
        x = self.item("Bill", "99.99")
        self.pay("Payment", "90", [(x, "90")])
        self.item("Expense", "8")
        self.item("Sale", "201")
        r = self.view()["reports"]
        self.assertEqual(self.balances()[x], 999)
        self.assertEqual(r["bs"]["Liabilities"], 999)
        self.assertEqual(r["cash"]["closing"], 10300)
        self.assertEqual(r["pl"]["Expenses"], 10799)
        self.assertEqual(r["bs"]["Earnings"], 9301)

    def test_reject_misapplied_amounts_and_partial_write(self):
        i = self.item("Invoice", "1")
        j = self.item("Invoice", "2")
        other = self.save("contact", kind="Customer", name="Orange")
        k = self.item("Invoice", "20", contact=other)
        before = self.view()
        for links in [
            [(i, "1"), (j, "2.01")],
            [(i, "1"), (k, "1")],
            [(i, "1"), (i, "1")],
        ]:
            with self.assertRaises(ValueError):
                self.pay("Receipt", "5", links)
            self.assertEqual(before, self.view())
        with self.assertRaises(ValueError):
            self.pay("Payment", "1", [(i, "1")])
        self.assertEqual(before, self.view())
        with book.readonly(self.path) as db:
            self.assertEqual(
                db.execute('select count(*) from "transaction"').fetchone()[0], 3
            )
            self.assertEqual(
                db.execute("select count(*) from assignment").fetchone()[0], 0
            )

    def test_bank_reconciliation_lock_and_rollback(self):
        a = self.item("Sale", "12.10")
        self.item("Expense", "0.10")
        for ids in [[a, a], [], [a]]:
            with self.assertRaises(ValueError):
                self.save(
                    "reconcile",
                    bank=self.bank,
                    day=self.today,
                    closing="12",
                    selected=ids,
                )
        self.save(
            "reconcile", bank=self.bank, day=self.today, closing="12.10", selected=[a]
        )
        before = self.view()
        self.assertEqual(before["acts"][1]["cleared"], [self.bank])
        with self.assertRaisesRegex(ValueError, "reconciled"):
            self.item("Sale", "5")
        self.assertEqual(self.view(), before)
        self.item("Invoice", "8")

    def test_double_entry_and_account_rename(self):
        i = self.save("account", name="Savings", role="BANK")
        self.save("account", id=i, name="Reserve", role="BANK")
        lines = [
            {"account": i, "debit": "101"},
            {"account": self.ids["Owner equity"], "credit": "100"},
        ]
        with self.assertRaises(ValueError):
            self.save("post", kind="Journal", day=self.today, lines=lines)
        lines.append({"account": self.ids["Service revenue"], "credit": "1"})
        self.save("post", kind="Journal", day=self.today, lines=lines)
        self.save(
            "post",
            kind="Journal",
            day=self.today,
            lines=[{"account": i, "credit": "7"}, {"account": self.bank, "debit": "7"}],
        )
        report = self.view()["reports"]
        self.assertEqual(report["cash"]["financing"], 10000)
        self.assertEqual(report["cash"]["closing"], 10100)
        self.assertEqual(sum(r["net"] for r in report["trial"]), 0)
        self.assertIn("Reserve", [a["name"] for a in self.view()["accounts"]])

    def test_draft_retry_stale_and_invalid_post(self):
        p = {
            "op": "draft",
            "request": "abc",
            "version": 2,
            "kind": "Invoice",
            "description": "First",
        }
        n = o.mutate(self.path, p)
        self.assertEqual(o.mutate(self.path, p), n)
        with self.assertRaises(ValueError):
            o.mutate(self.path, dict(p, kind="Bill"))
        with self.assertRaisesRegex(ValueError, "another tab"):
            o.mutate(self.path, dict(p, request="new"))
        with self.assertRaises(ValueError):
            self.item("Invoice", "-7", draft=n)
        self.assertEqual(len(self.view()["drafts"]), 1)
        self.item("Invoice", "7", draft=n, ref="abc")
        self.assertEqual(self.view()["drafts"], [])
        with self.assertRaises(ValueError):
            self.item("Invoice", "7", ref="abc")

    def test_rename_contact_company_and_isolation(self):
        self.save(
            "contact",
            kind="Customer",
            id=self.cust,
            name="New",
            email="new@example.org",
        )
        self.save("company", name="Another")
        self.assertEqual(self.view()["company"]["name"], "Another")
        self.assertEqual(self.view()["contacts"][0]["name"], "New")
        fresh = o.snapshot(
            self.folder / (o.initialize(self.folder, "Blank") + ".sqlite")
        )
        self.assertFalse(fresh["contacts"] or fresh["acts"])

    def test_schedules_anchor_and_review(self):
        feb = o.shift(date(2026, 1, 31), "Monthly", 31)
        self.assertEqual(o.shift(feb, "Monthly", 31), date(2026, 3, 31))
        self.item("Invoice", "10", frequency="Weekly")
        with self.assertRaisesRegex(ValueError, "not due"):
            self.save("run", id=1)
        self.save("toggle", id=1)
        with self.assertRaises(ValueError):
            self.save("run", id=1)
        self.save("toggle", id=1)
        with o.transaction(self.path, True) as (conn, _s):
            conn.exec_driver_sql("update schedules set next_day=?", (self.today,))
        self.save("run", id=1)
        self.assertEqual(len(self.view()["acts"]), 2)
        self.assertEqual(
            self.view()["schedules"][0]["next_day"],
            (date.today() + timedelta(days=7)).isoformat(),
        )
        with self.assertRaises(ValueError):
            self.save("run", id=1)

    def test_recurring_dates_cannot_be_posted_twice(self):
        start = date.today() - timedelta(days=14)
        self.item("Expense", "14.50", day=start.isoformat(), frequency="Weekly")
        occurrence = (start + timedelta(days=7)).isoformat()
        request = dict(op="run", id=1, request=uuid.uuid4().hex,
                       version=self.view()["company"]["version"])
        first = o.mutate(self.path, request)
        self.assertEqual(o.mutate(self.path, request), first)
        self.save("run", id=1)
        for when in (occurrence, self.today):
            with self.assertRaisesRegex(ValueError, "already posted"):
                self.save("schedule", id=1, frequency="Weekly", day=when)
        # Older books can already point to a date that was posted.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE schedules SET next_day=?", (occurrence,))
            db.execute("ALTER TABLE schedules DROP COLUMN last_posted")
        with self.assertRaisesRegex(ValueError, "already posted"):
            self.save("run", id=1)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.save("schedule", id=1, day=tomorrow)
        self.assertEqual(self.view()["schedules"][0]["last_posted"], self.today)
        self.assertEqual(len(self.view()["acts"]), 3)

    def test_reconciled_recurrence_rolls_back_then_reopens(self):
        start = (date.today() - timedelta(days=7)).isoformat()
        first = self.item("Sale", "16", day=start, frequency="Weekly")
        statement = self.save("reconcile", bank=self.bank, day=self.today, closing="16", selected=[first])
        with self.assertRaisesRegex(ValueError, "reconciled"):
            self.save("run", id=1)
        self.assertEqual(len(self.view()["acts"]), 1)
        self.assertEqual(self.view()["schedules"][0]["next_day"], self.today)
        self.save("reopen", id=statement, reason="Correct test statement")
        self.save("run", id=1)
        self.assertEqual(len(self.view()["acts"]), 2)

    def test_csv_to_editable_book(self):
        f = self.folder / "input.sqlite"
        db = archive.connect(f)
        key = archive.ingest(db, "journal-v1", J, C)
        db.close()
        before = f.read_bytes()
        with book.readonly(f) as db:
            self.path = self.folder / (
                o.initialize(self.folder, "Converted", source=(db, key, ROLES))
                + ".sqlite"
            )
        self.assertEqual(self.view()["company"]["source"], key)
        self.assertEqual(len(self.view()["acts"]), 6)
        self.assertEqual(f.read_bytes(), before)

    def test_qbo_to_live_receipt_and_supplier_payment(self):
        f = self.folder / "source.sqlite"
        db = archive.connect(f)
        raw = self.folder / "capture"
        raw.mkdir()
        qbo.capture(raw, *qbo.fixture(), self.folder / "mock-token")
        key = qbo.c.store(db, qbo.c.QBO, raw)
        qbo.q.migrate(db, key, self.folder / "replay.sqlite")
        snap = db.execute("SELECT id FROM sources").fetchone()[0]
        controls, _ = archive.read(db, snap)
        db.close()
        before = f.read_bytes()
        with book.readonly(f) as db:
            self.path = self.folder / (
                o.initialize(
                    self.folder,
                    "Converted",
                    source=(db, snap, controls["qbo"]["roles"]),
                )
                + ".sqlite"
            )
        self.accounts()
        rows = {a["num"]: a for a in self.view()["acts"]}
        self.cust = rows["10"]["contact"]
        self.vendor = rows["13"]["contact"]
        self.pay("Receipt", "1500", [(rows["10"]["id"], "1500")])
        self.pay("Payment", "150", [(rows["13"]["id"], "150")])
        self.assertEqual(self.balances()[rows["10"]["id"]], 0)
        self.assertEqual(self.balances()[rows["13"]["id"]], 0)
        self.assertEqual(self.balances()[rows["11"]["id"]], 184999)
        self.assertEqual(self.view()["reports"]["cash"]["closing"], 405001)
        self.assertEqual(f.read_bytes(), before)

    def test_equipment_bill_excludes_non_cash_and_allocates_partial_payments(self):
        x = self.item(
            "Bill",
            "950",
            items=[
                {"account": self.ids["Equipment"], "amount": "900"},
                {"account": self.ids["Supplies"], "amount": "50"},
            ],
        )
        self.assertEqual(self.view()["reports"]["cash"].get("investing", 0), 0)
        self.pay("Payment", "475", [(x, "475")])
        cash = self.view()["reports"]["cash"]
        self.assertEqual((cash["operating"], cash["investing"]), (-2500, -45000))
        self.pay("Payment", "475", [(x, "475")])
        self.assertEqual(self.view()["reports"]["cash"]["investing"], -90000)
        self.assertEqual(o.check(self.path)["entries"], 3)

    def test_integrity_check_and_corruption(self):
        a = self.item("Sale", "26")
        self.save(
            "reconcile", bank=self.bank, day=self.today, closing="26", selected=[a]
        )
        self.assertEqual(o.check(self.path)["entries"], 1)
        with o.transaction(self.path, True) as (conn, _s):
            conn.exec_driver_sql("UPDATE statements SET closing=closing+1")
        with self.assertRaisesRegex(ValueError, "Statement"):
            o.check(self.path)
