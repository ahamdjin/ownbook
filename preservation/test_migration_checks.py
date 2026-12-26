"""Regression tests for manual imports. All records are synthetic."""
import base64
import io
import json
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import TestCase

import archive
import import_review
import operations
import portable
import qbo_files
import qbo_migration
import xero_files
import xero_migration
from migration import verify
from qbo_files.test_files import fixture, upload
from xero_files.test_files import example


def change(payload, index, before, after):
    f = payload["files"][index]
    original = base64.b64decode(f["data"]).decode()
    assert before in original
    payload["files"][index] = upload(f["name"], original.replace(before, after).encode())


def add(payload, name, text):
    payload["files"].append(upload(name, text.encode()))


def split(explicit=False):
    p = example()
    old = "4,01/02/2026,Receivable Payment,Maple,INV1,110,,25"
    extra = ("\n5,01/02/2026,Receivable Invoice,Maple,INV2,110,15,"
             "\n5,01/02/2026,Receivable Invoice,Maple,INV2,400,,15")
    change(p, 1, old, (old if explicit else old[:-2] + "10\n" + old.replace("INV1", "INV2")[:-2] + "15") + extra)
    if explicit:
        change(p, 1, "Receivable Payment,Maple,INV1", "Receivable Payment,Maple,PMT-04")
        add(p, "Allocations.csv", "Journal ID,Applied To,Amount Applied\n4,INV1,10\n4,INV2,15\n")
    change(p, 2, "110,100,", "110,115,")
    change(p, 2, "400,,125", "400,,140")
    change(p, 3, ",125,100", ",125,115\nMaple,INV2,01/02/2026,01/15/2026,15,0")
    return p


def credit(label="Credit Note", vendor=False):
    p = example()
    account = "500" if vendor else "400"
    if label != "Credit Note":
        account = "100"
    side = "Payable" if vendor else "Receivable"
    first, second = ("200", account) if vendor else (account, "110")
    prefix = f"5,01/03/2026,{side} {label},Maple,C1,"
    change(p, 1, "110,,25", "110,,25\n" + prefix + first + ",10,\n" + prefix + second + ",,10")
    if vendor:
        change(p, 2, "200,,55", "200,,45")
        change(p, 4, ",55,55", ",55,49")
    else:
        change(p, 2, "110,100,", "110,90,")
        change(p, 3, ",125,100", ",125,94")
    if account == "100":
        change(p, 2, "100,225,", "100,215," if vendor else "100,235,")
    elif vendor:
        change(p, 2, "500,55,", "500,45,")
    else:
        change(p, 2, "400,,125", "400,,115")
    add(p, "Bills credits.csv" if vendor else "Invoices credits.csv",
        "ContactName,CreditNoteNumber,CreditNoteDate,Total,RemainingCredit,Type\n"
        f"Maple,C1,01/03/2026,-10,-4,{label}\n")
    add(p, "Allocations.csv", "Journal ID,Applied To,Amount Applied\n5," + ("B1" if vendor else "INV1") + ",6\n")
    return p


class Imports(TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(archive.connect(":memory:")))

    def checked(self, p):
        key, review = xero_files.save(self.db, p)
        self.assertIsNone(review.get("blocked"))
        journal, controls, _ = xero_migration.translate(self.db, key)
        verify(journal, controls, "journal-v1")
        return key, review, json.loads(controls)

    def test_splits(self):
        for explicit in (True, False):
            key, review, c = self.checked(split(explicit))
            self.assertEqual(review["allocations"]["splitPayments"], 1)
            self.assertEqual([(a["reference"], a["amount"]) for a in c["documents"]["p4"]["applied"]],
                             [("INV1", "10.00"), ("INV2", "15.00")])
            self.assertEqual(self.checked(split(explicit))[0], key)

    def test_credits(self):
        for label in ("Credit Note", "Prepayment", "Overpayment"):
            for vendor in (True, False):
                with self.subTest(label=label, vendor=vendor):
                    _, review, c = self.checked(credit(label, vendor))
                    self.assertEqual(review["allocations"]["creditApplications"], 1)
                    doc, = [d for d in c["documents"].values() if d["reference"] == "C1"]
                    self.assertEqual(doc["kind"], "VendorCredit" if vendor else "CreditMemo")
                    self.assertEqual(doc["unapplied"], "4.00")

    def test_invalid_allocations(self):
        for replacement in ("4,INV2,14", "4,INV1,15", "4,NO,15", "99,INV2,15"):
            p = split(True)
            change(p, -1, "4,INV2,15", replacement)
            self.assertTrue(xero_files.save(self.db, p)[1].get("blocked"))

    def test_restored_book(self):
        for p in (credit(), credit("Prepayment", True), split(True)):
            key, _, _ = self.checked(p)
            buf = io.BytesIO()
            portable.write_zip(self.db, key, buf)
            root = Path(self.enterContext(tempfile.TemporaryDirectory()))
            with closing(archive.connect(root / "restore.db")) as dest:
                self.assertEqual(portable.import_zip(dest, buf, key), key)
                import_review.verify_workspace(dest, key, root)
                snap = dest.execute("SELECT id FROM sources").fetchone()[0]
                c, _ = archive.read(dest, snap)
                uid = operations.initialize(root, "Restored", preview=True,
                                            source=(dest, snap, c["xero"]["roles"]))
                state = operations.snapshot(root / (uid + ".sqlite"), c["from"], c["through"])
                self.assertEqual(len(state["acts"]), 5)

    def test_xero_credit_application_limit_and_replay(self):
        for vendor, kind, target in [(False, "CreditMemo", "Invoice"), (True, "VendorCredit", "Bill")]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                key, _, _ = self.checked(credit(vendor=vendor))
                root = Path(folder)
                import_review.verify_workspace(self.db, key, root)
                snap = self.db.execute("SELECT snapshot FROM workspace_checks WHERE capture=?", (key,)).fetchone()[0]
                controls, _ = archive.read(self.db, snap)
                uid = operations.initialize(root, "Credit limits", preview=True,
                                            source=(self.db, snap, controls["xero"]["roles"]))
                path = root / (uid + ".sqlite")

                def balances():
                    return {a["kind"]: (a["id"], a["balance"]) for a in operations.snapshot(path)["acts"]}

                before = balances()
                self.assertEqual(before[kind][1], 400)
                args = dict(request="credit-over-limit", version=0, op="apply", id=before[kind][0],
                            allocations=[dict(id=before[target][0], amount="4.01")])
                with self.assertRaisesRegex(ValueError, "exceeds"):
                    operations.mutate(path, args)
                self.assertEqual(balances(), before)
                args.update(request="credit-partial", allocations=[dict(id=before[target][0], amount="3.99")])
                operations.mutate(path, args)
                operations.mutate(path, args)
                after = balances()
                self.assertEqual(after[kind][1], 1)
                self.assertEqual(after[target][1], before[target][1] - 399)
                self.assertEqual(operations.check(path)["entries"], 5)

    def test_lists(self):
        p = fixture()
        add(p, "Customers 2.csv", "Customer,Email\nAnother,another@example.com\n")
        add(p, "Products 2.csv", "Product/Service,Type,Income Account,Sales Price\nReview,Service,Consulting income,50\n")
        key, r = qbo_files.save(self.db, p)
        self.assertIsNone(r.get("blocked"))
        verify(*qbo_migration.convert(self.db, key), "journal-v1")
        change(p, -2, "Another", "Juniper Studio")
        self.assertIn("Duplicate", qbo_files.save(self.db, p)[1]["blocked"])

    def test_controls(self):
        for xero in (False, True):
            p, save = (example(), xero_files.save) if xero else (fixture(), qbo_files.save)
            name, month, cost = ("Fees", "Jan 2026", 55) if xero else ("Rent", "Dec 2026", 1400)
            add(p, "Profit and Loss.csv", f"Account,{month}\n{name},{cost}\n")
            _, r = save(self.db, p)
            self.assertIsNone(r.get("blocked"))
            self.assertEqual(r["periodChecks"][0]["checked"], 1)
            self.assertEqual(r["dateChecks"], "Totals")
            change(p, -1, month, "Nov 2026")
            self.assertIn(name, save(self.db, p)[1]["blocked"])

    def test_large_originals(self):
        from preservation.limits import BATCH_FILES
        for xero in (False, True):
            p, save = (example(), xero_files.save) if xero else (fixture(), qbo_files.save)
            # Exceed both previous limits while exercising complete import and backup replay.
            big = b"%PDF-1.7\n" + b"x" * (33 * 1024**2)
            p["files"].append(upload("Original.pdf", big))
            for i in range(45):
                add(p, f"Receipt-{i}.pdf", f"%PDF-1.7\n{i}")
            key, r = save(self.db, p)
            self.assertIsNone(r.get("blocked"))
            self.assertEqual(len(r["originals"]), len(p["files"]))
            buf = io.BytesIO()
            portable.write_zip(self.db, key, buf)
            with closing(archive.connect(":memory:")) as dest:
                self.assertEqual(portable.import_zip(dest, buf, key), key)
                data = xero_migration.translate(dest, key) if xero else qbo_migration.convert(dest, key)
                verify(*data[:2], "journal-v1")
            p["files"] = [upload("Receipt.pdf", b"1")] * (BATCH_FILES + 1)
            with self.assertRaisesRegex(ValueError, str(BATCH_FILES)):
                save(self.db, p)

    def test_shifted_expense(self):
        from zipfile import ZipFile
        from openpyxl import load_workbook
        p = fixture()
        new = io.BytesIO()
        with ZipFile(io.BytesIO(base64.b64decode(p["files"][0]["data"]))) as source, ZipFile(new, "w") as output:
            for name in source.namelist():
                raw = source.read(name)
                if name.endswith(".xlsx"):
                    wb = load_workbook(io.BytesIO(raw))
                    for cell in wb.active["B"]:
                        if cell.value == "2026-12-06":
                            cell.value = "2026-11-06"
                    tmp = io.BytesIO()
                    wb.save(tmp)
                    raw = tmp.getvalue()
                output.writestr(name, raw)
        p["files"][0] = upload("QuickBooks.zip", new.getvalue())
        add(p, "Profit and Loss.csv", "Profit and Loss\nNorthline Consulting\nDecember 1 - 31, 2026\nAccount,Amount\nRent,1400\n")
        self.assertIn("Rent", qbo_files.save(self.db, p)[1]["blocked"])

    def test_balance_sheet(self):
        p = example()
        add(p, "Balance Sheet.csv", "As of 2026-01-31\nAccount,Amount\nChecking,225\nAccounts Payable,55\nCapital,200\n")
        self.assertEqual(self.checked(p)[1]["periodChecks"][0]["checked"], 3)
        change(p, -1, "225", "225.01")
        self.assertIn("Checking", xero_files.save(self.db, p)[1]["blocked"])

    def test_xero_export_limit(self):
        p = example()
        def append(index, text):
            f = p["files"][index]
            p["files"][index] = upload(f["name"], base64.b64decode(f["data"]) + text.encode())
        append(1, "".join(
            f"{i+4},01/02/2026,Receivable Invoice,Maple,INV{i+1},110,1,\n"
            f"{i+4},01/02/2026,Receivable Invoice,Maple,INV{i+1},400,,1\n"
            for i in range(1, 501)))
        change(p, 2, "110,100,", "110,600,")
        change(p, 2, "400,,125", "400,,625")
        append(3, "".join(f"Maple,INV{i+1},01/02/2026,01/15/2026,1,1\n" for i in range(1, 500)))
        self.assertIn("INV501", xero_files.save(self.db, p)[1]["blocked"])
        add(p, "Invoices 2.csv", "ContactName,InvoiceNumber,InvoiceDate,DueDate,Total,AmountDue\n"
            "Maple,INV501,01/02/2026,01/15/2026,1,1\n")
        _, r, c = self.checked(p)
        self.assertEqual(r["batchWarnings"], ["Invoices.csv"])
        self.assertEqual(len([d for d in c["documents"].values() if d["kind"] == "Invoice"]), 501)

    def test_supplier_split(self):
        p = example()
        change(p, 1, "110,,25", "110,,25\n"
               "5,01/02/2026,Payable Invoice,Maple,B2,500,15,\n"
               "5,01/02/2026,Payable Invoice,Maple,B2,200,,15\n"
               "6,01/03/2026,Payable Payment,Maple,PMT-06,100,,25\n"
               "6,01/03/2026,Payable Payment,Maple,B1,200,10,\n"
               "6,01/03/2026,Payable Payment,Maple,B2,200,15,")
        change(p, 2, "100,225,", "100,200,")
        change(p, 2, "200,,55", "200,,45")
        change(p, 2, "500,55,", "500,70,")
        change(p, 4, ",55,55", ",55,45\nMaple,B2,01/02/2026,01/15/2026,15,0")
        _, r, c = self.checked(p)
        self.assertEqual(len(c["documents"]["p6"]["applied"]), 2)
        self.assertEqual(c["documents"]["p6"]["reference"], "PMT-06")

    def test_credit_on_account(self):
        p = credit("Overpayment")
        p["files"].pop()
        change(p, 3, ",125,94", ",125,100")
        change(p, 5, "-10,-4", "-10,-10")
        _, r, c = self.checked(p)
        self.assertEqual(r["allocations"]["creditApplications"], 0)
        self.assertEqual([d["unapplied"] for d in c["documents"].values() if d.get("creditType")], ["10.00"])
