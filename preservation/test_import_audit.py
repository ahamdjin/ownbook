"""Regression cases from the manual migration audit, including archive replay."""
import base64
import io
import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import archive
import import_review
import operations
import portable
import qbo_files
import xero_files
from .test_manual_integrity import append, books
from .test_migration_checks import add, change, example, fixture, split


def roundtrip(provider, payload, inspect=None, *, writable=False, before_save=None):
    """Verify the restored capture and reopen a second book independently."""
    if writable and operations.te.enabled() and not os.environ.get("OWNBOOK_TEST_CLUSTER"):
        raise RuntimeError("Run writable native tests via benchmarks/isolated_tryton.py")
    with TemporaryDirectory() as folder, closing(archive.connect(":memory:")) as db, \
            closing(archive.connect(":memory:")) as restored:
        if before_save:
            before_save(db, provider, payload)
        key, review = provider.save(db, payload)
        if review.get("blocked"):
            raise ValueError(review["blocked"])
        buf = io.BytesIO()
        portable.write_zip(db, key, buf)
        if portable.import_zip(restored, buf, key) != key:
            raise AssertionError("Restored capture changed")
        download = qbo_files.original if provider is qbo_files else xero_files.download
        expected = {f["name"]:base64.b64decode(f["data"]) for f in payload["files"]}
        actual = {f["name"]:download(restored, key, f["sha256"])[0] for f in review["originals"]}
        if actual != expected:
            raise AssertionError("Restored source files do not match uploads")
        root = Path(folder)
        result = import_review.verify_workspace(restored, key, root)
        if not result["workingBookVerified"]:
            raise AssertionError(result)
        snap = restored.execute("SELECT id FROM sources").fetchone()[0]
        c, _ = archive.read(restored, snap)
        uid = operations.initialize(root, "Restored", preview=not writable,
                                    source=(restored, snap, (c.get("qbo") or c["xero"])["roles"]))
        path = root / (uid + ".sqlite")
        return inspect(path) if inspect else operations.snapshot(path, c["from"], c["through"])


def opened(p, inspect=None):
    return roundtrip(xero_files if p["company"] == "Maple Demo" else qbo_files, p, inspect)


def statement(make, closing, status="No"):
    p = make()
    if make == books:
        for i in (1, 2):
            change(p, i, "Bravo,2,R", "Bravo,2,")
        rows = ("2025-12-01,1,Checking,Yes,75,2026-02-28\n"
                f"2026-02-01,2,Checking,{status},{closing},2026-02-28\n")
    else:
        rows = ("2026-01-02,1,Checking,Yes,200,2026-01-31\n"
                f"2026-01-02,INV1,Checking,{status},{closing},2026-01-31\n")
    add(p, "Bank Reconciliation.csv", "Date,Reference,Account,Cleared,Statement Ending Balance,Statement Date\n" + rows)
    return p


def open_report(gross=4500, paid=3000, due="2026-12-25"):
    p = fixture()
    add(p, "Open Invoices.csv", "Num,Amount,Open Balance,Amount Paid,Due Date\n"
        f"INV-1042,{gross},1500,{paid},{due}\nINV-1043,2350,2350,0,2026-12-25\n")
    return p


class Audit(TestCase):
    def reject(self, p, msg):
        with self.assertRaisesRegex(ValueError, msg):
            opened(p)

    def test_ambiguous_contact(self):
        p = split()
        change(p, 3, "AmountDue", "AmountDue,ContactID")
        change(p, 3, "125,115", "125,115,C1")
        change(p, 3, "15,0", "15,0,C2")
        self.reject(p, "contact ID")
        change(p, 3, "15,0,C2", "15,0,C1")
        self.assertEqual(len({a["contact"] for a in opened(p)["acts"] if a["kind"] == "Invoice"}), 1)

    def test_open_totals(self):
        for kw in (dict(gross=99999), dict(paid=0)):
            with self.subTest(kw=kw):
                self.reject(open_report(**kw), "amount|total")
        self.assertEqual(next(a["balance"] for a in opened(open_report())["acts"] if a["num"] == "T102"), 150000)

    def test_statements(self):
        for make, balance in ((books, 75), (example, 200)):
            with self.subTest(make=make):
                self.reject(statement(make, 9999), "statement")
                s = opened(statement(make, balance))
                self.assertEqual([r["closing"] for r in s["statements"]], [balance*100])
                self.assertEqual(sum(bool(a["cleared"]) for a in s["acts"]), 1)

    def test_accounts(self):
        for i, value, good, bad in ((3, "125,100", "400", "500"), (4, "55,55", "500", "400")):
            with self.subTest(i=i):
                p = example()
                change(p, i, "AmountDue", "AmountDue,AccountCode,Description,LineAmount")
                change(p, i, value, f"{value},{bad},Test,{value.split(',')[0]}")
                self.reject(p, "account")
                change(p, i, f",{bad},Test", f",{good},Test")
                opened(p)

    def test_dates(self):
        self.reject(open_report(due="2010-12-01"), "due date")
        p = example()
        change(p, 3, "01/15/2026", "01/15/2016")
        self.reject(p, "due date")
        p = split()
        change(p, 3, "AmountDue", "AmountDue,FullyPaidOnDate")
        change(p, 3, ",15,0", ",15,0,03/12/2004")
        self.reject(p, "paid date")
        change(p, 3, "03/12/2004", "01/02/2026")
        opened(p)

    def test_products(self):
        for p, name, rows in (
            (fixture(), "Products and Services 2.csv", "Product/Service,Type,Income Account,Sales Price,Taxable,SKU,Sales Description\nConsult,Service,Consulting income,125,Yes,00097,Hourly consult\n"),
            (example(), "Items.csv", "ItemCode,ItemName,SalesAccount,SalesUnitPrice,SalesDescription,SalesTaxRate\n00097,Consult,400,125,Hourly consult,Taxable\n"),
        ):
            with self.subTest(name=name):
                add(p, name, rows)
                item = next(a for a in opened(p)["products"] if a["name"] == "Consult")
                self.assertEqual((item.get("sku"), item["description"], item["taxable"]), ("00097", "Hourly consult", True))

    def test_contacts(self):
        for p, name, rows in (
            (fixture(), "Vendors.csv", "Vendor,Email,Phone,Address\nTest Pty,c@example.com,01234,102 Hall St\n"),
            (example(), "Contacts.csv", "ContactName,EmailAddress,PhoneNumber,POAddressLine1,IsCustomer\nTest Pty,c@example.com,01234,102 Hall St,True\nNew Person,n@example.com,04321,5 Street,\n"),
        ):
            with self.subTest(name=name):
                add(p, name, rows)
                people = {a["name"]: a for a in opened(p)["contacts"]}
                c = people["Test Pty"]
                self.assertEqual((c["email"], c.get("phone"), c["address"]), ("c@example.com", "01234", "102 Hall St"))
                if name == "Contacts.csv":
                    self.assertEqual(people["New Person"]["kind"], "Contact")

    def test_year_end(self):
        q = books()
        change(q, 3, "Services,,100\nRetained Earnings,,0", "Services,,25\nRetained Earnings,,75")
        x = example()
        x.update(through="2026-06-30", fiscalStartMonth=4)
        append(x, 0, "310,Retained Earnings,Equity\n")
        change(x, 2, "400,,125\n500,55,", "310,,70")
        for p, start, end, retained, income in ((q,"2026-01-01","2026-12-31",7500,2500),
                                                (x,"2026-04-01","2026-06-30",7000,0)):
            with self.subTest(start=start):
                r = opened(p, lambda path: operations.snapshot(path, start, end))["reports"]
                trial = {a["name"]:a["net"] for a in r["trial"]}
                self.assertEqual((trial["Retained Earnings"], trial["Services"]), (-retained, -income))
                self.assertEqual(r["bs"]["Earnings"], income)
                self.assertEqual(sum(trial.values()), 0)

    def test_reopened_damage_prevents_verification(self):
        from unittest.mock import patch

        real = operations.snapshot
        for make in (example, fixture):
            for fault in ("contact", "payment", "posting"):
                def damaged(*args, **kwargs):
                    s = real(*args, **kwargs)
                    if fault == "contact":
                        s["contacts"][0]["phone"] = "wrong"
                    if fault == "payment":
                        a = next(a for a in s["acts"] if a["kind"] == "Receipt")
                        a["links"][0]["amount"] += 1
                    if fault == "posting":
                        a = next(a for a in s["acts"] if a["kind"] == "Invoice")
                        a["lines"][0]["account"] = a["lines"][1]["account"]
                    return s

                with self.subTest(make=make, fault=fault), patch.object(operations, "snapshot", damaged):
                    self.reject(make(), "contact details|payment allocations|account allocations")

    def test_tax_flag_and_unmapped_code(self):
        for label, taxable in (("No Tax", False), ("Sales Tax (7.5%)", True), ("Unknown", None)):
            p = example()
            add(p, "Items.csv", "ItemCode,ItemName,SalesAccount,SalesUnitPrice,SalesTaxRate\n"
                f"00097,Consult,400,125,{label}\n")
            if taxable is None:
                self.reject(p, "sales tax")
            else:
                item, = opened(p)["products"]
                self.assertEqual((item["salesTaxCode"], item["taxable"]), (label, taxable))

    def test_document_contact_details(self):
        p = example()
        change(p, 3, "AmountDue", "AmountDue,EmailAddress,POAddressLine1,PhoneNumber")
        change(p, 3, "125,100", "125,100,maple@example.com,20 Main,00880")
        for c in opened(p)["contacts"]:
            self.assertEqual((c["email"], c["address"], c["phone"]), ("maple@example.com", "20 Main", "00880"))

    def test_open_only_statement(self):
        for make in (books, example):
            with self.subTest(make=make):
                p = statement(make, 0)
                change(p, -1, "Yes,75," if make is books else "Yes,200,", "No,0,")
                if make is books:
                    for i in (1, 2):
                        change(p, i, "Alpha,1,R", "Alpha,1,")
                state = opened(p)
                self.assertEqual([r["closing"] for r in state["statements"]], [0])
                self.assertFalse(any(a["cleared"] for a in state["acts"]))

    def test_unpaid_bill_and_phone_only_list(self):
        p = fixture()
        add(p, "Vendors.csv", "Vendor,Phone\nCedar Office,00123\n")
        add(p, "Unpaid Bills.csv", "Num,Amount,Open Balance,Amount Paid,Due Date\nB-138,951,950,0,2026-12-18\n")
        self.reject(p, "amount")
        change(p,-1,"951,950","950,950")
        s = opened(p)
        self.assertEqual(next(c["phone"] for c in s["contacts"] if c["name"] == "Cedar Office"), "00123")
