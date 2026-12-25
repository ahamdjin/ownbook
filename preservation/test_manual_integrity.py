"""Exercise both file importers, archive replay and the actual working register."""
import base64
import io
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import TestCase

import archive
import import_review
import operations
import portable
import qbo_files
import xero_files
from .test_migration_checks import add, change, credit, example, fixture


def append(p, i, text):
    f = p["files"][i]
    f["data"] = base64.b64encode(base64.b64decode(f["data"]) + text.encode()).decode()


def books():
    p = dict(company="Report demo", companyId="100", companyType="sandbox",
             confirmed=True, files=[], through="2026-12-31", **{"from": "2025-01-01"})
    ledger = ("Date,Transaction Type,Account,Debit,Credit,Name,Num,Clr\n"
              "2025-12-01,Deposit,Checking,75,,Alpha,1,R\n2025-12-01,Deposit,Services,,75,Alpha,1,\n"
              "2026-02-01,Deposit,Checking,25,,Bravo,2,R\n2026-02-01,Deposit,Services,,25,Bravo,2,\n")
    add(p, "Account List.csv", "Account,Type,Detail Type\nChecking,Bank,Checking\n"
        "Services,Income,ServiceFeeIncome\nRetained Earnings,Equity,RetainedEarnings\n")
    add(p, "Journal.csv", "Journal\n" + ledger)
    add(p, "General Ledger.csv", ledger)
    add(p, "Trial Balance.csv", "Account,Debit,Credit\nChecking,100,\nServices,,100\nRetained Earnings,,0\n")
    return p


def spend():
    p = example()
    append(p, 1, "5,01/09/2026,Spend Money,Blue Window Co,SP-09,500,20,\n"
           "5,01/09/2026,Spend Money,Blue Window Co,SP-09,100,,20\n")
    change(p, 1, "Debit,Credit", "Debit,Credit,Description")
    change(p, 1, "500,20,", "500,20,,Office cleaning")
    change(p, 2, "100,225,", "100,205,")
    change(p, 2, "500,55,", "500,75,")
    return p


class Integrity(TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(archive.connect(":memory:")))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def save(self, p):
        return (xero_files if p["company"] == "Maple Demo" else qbo_files).save(self.db, p)

    def reject(self, p, msg):
        with self.assertRaisesRegex(ValueError, msg):
            key, review = self.save(p)
            if review.get("blocked"):
                raise ValueError(review["blocked"])
            import_review.verify_workspace(self.db, key, Path(self.enterContext(tempfile.TemporaryDirectory())))

    def reopen(self, p):
        key, review = self.save(p)
        self.assertFalse(review.get("blocked"), review.get("blocked"))
        buf = io.BytesIO()
        portable.write_zip(self.db, key, buf)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with closing(archive.connect(":memory:")) as db:
            self.assertEqual(portable.import_zip(db, buf, key), key)
            self.assertTrue(import_review.verify_workspace(db, key, self.root)["workingBookVerified"])
            snap = db.execute("SELECT id FROM sources").fetchone()[0]
            c, _ = archive.read(db, snap)
            uid = operations.initialize(self.root, "Restored", preview=True,
                                        source=(db, snap, (c.get("qbo") or c["xero"])["roles"]))
            state = operations.snapshot(self.root / (uid + ".sqlite"), c["from"], c["through"])
            return {a["num"]: a for a in state["acts"]}

    def test_headers(self):
        for make, i, col in ((books, 3, "Account,"), (example, 2, "Account Code,")):
            for header, msg in (("Trial Balance\nOther Company", "company"),
                                ("Trial Balance\nAs of December 31, 2024", "date|closes|period")):
                with self.subTest(make=make, header=header):
                    p = make()
                    change(p, i, col, header + "\n" + col)
                    self.reject(p, msg)

    def test_parties(self):
        p = fixture()
        add(p, "Vendors.csv", "Vendor,Email\nFieldwork Co,hello@example.com\n")
        row = self.reopen(p)["T105"]
        self.assertEqual((row["party"], row["detail"]["description"]), ("Fieldwork Co", "December rent"))
        row = self.reopen(spend())["j5"]
        self.assertEqual((row["party"], row["detail"]["description"]), ("Blue Window Co", "Office cleaning"))

    def test_paid(self):
        for columns, values in (("Status", "Paid"), ("InvoiceAmountPaid,AmountCredited", "0,0")):
            p = example()
            change(p, 3, "AmountDue", "AmountDue," + columns)
            change(p, 3, "125,100", "125,100," + values)
            self.reject(p, "paid|Paid|balance")
        p = fixture()
        add(p, "Open Invoices.csv", "Num,Open Balance,Status\nINV-1042,1500,Paid\nINV-1043,2350,Open\n")
        self.reject(p, "paid|Paid|balance")

    def test_statements(self):
        for p, rows in ((books(), "2025-12-01,1,Checking,Yes,75\n2026-02-01,2,Checking,Yes,100\n"),
                        (example(), "2026-01-02,1,Checking,Yes,225\n2026-01-02,INV1,Checking,Yes,225\n")):
            add(p, "Bank Reconciliation.csv", "Date,Reference,Account,Cleared,Statement ending balance\n" + rows)
            self.assertEqual(sum(bool(a["cleared"]) for a in self.reopen(p).values()), 2)
            change(p, -1, "Yes,", "Yes,1")
            self.reject(p, "statement|Statement")

    def test_closed(self):
        p = books()
        change(p, 3, "Services,,100\nRetained Earnings,,0", "Services,,25\nRetained Earnings,,75")
        add(p, "Balance Sheet.csv", "As of 2026-12-31\nAccount,Amount\nRetained Earnings,75\n")
        self.assertEqual(len(self.reopen(p)), 2)
        change(p, 3, ",,25", ",,24")
        self.reject(p, "disagrees")

    def test_revision(self):
        p = example()
        for n, dr, cr in ((5, ",125", "125,"), (6, "125,", ",125")):
            prefix = f"{n},01/02/2026,Receivable Invoice,Maple,INV1,"
            append(p, 1, f"{prefix}110,{dr}\n{prefix}400,{cr}\n")
        acts = self.reopen(p)
        self.assertEqual(len(acts), 6)
        self.assertEqual([a["balance"] for a in acts.values() if a["kind"] == "Invoice"], [10000])
        change(p, 1, "5,01/02/2026,Receivable Invoice,Maple,INV1,400,125,", "5,01/02/2026,Receivable Invoice,Maple,INV1,500,125,")
        self.reject(p, "reversal|revision")

    def test_xero_fiscal_year(self):
        p = example()
        p.update(through="2026-06-30", fiscalStartMonth=4)
        append(p, 0, "310,Retained Earnings,Equity\n")
        change(p, 2, "400,,125\n500,55,", "310,,70")
        self.assertEqual(len(self.reopen(p)), 4)
        p.update(fiscalStartMonth=1)
        self.reject(p, "Trial Balance")

    def test_period_cutoff(self):
        p = example()
        change(p, 2, "Account Code,", "Trial Balance\nMaple Demo\nAs at 31 January 2026\nAccount Code,")
        p["through"] = "2026-02-28"
        self.reject(p, "closes")
        p["through"] = "2026-01-31"
        self.assertEqual(self.save(p)[1]["closingDate"], p["through"])

    def test_qbo_ledger_flags(self):
        p = books()
        change(p, 1, ",R\n", ",\n")
        self.assertTrue(all(a.get("marked") for a in self.reopen(p).values()))
        change(p, 1, "Alpha,1,\n", "Alpha,1,No\n")
        self.reject(p, "Conflicting bank flags")

    def test_paid_breakdown(self):
        p = credit()
        change(p, 3, "AmountDue", "AmountDue,InvoiceAmountPaid,AmountCredited,Status")
        change(p, 3, "125,94", "125,94,25,6,Partially paid")
        self.assertEqual(len(self.reopen(p)), 5)
        change(p, 3, "25,6,", "26,5,")
        self.reject(p, "amount paid")

    def test_reopened_evidence(self):
        from preservation.bank_history import verify
        proof = {"manualDetails": {"abc": {"contact": ["Vendor", "v1"], "description": "Delivery"}}}
        state = dict(statements=[], sourceDirectory=[dict(kind="Vendor", source_id="v1", local_id=3)])
        acts = {"abc": dict(contact=None, detail={})}
        with self.assertRaisesRegex(ValueError, "contact"):
            verify(state, proof, acts, {})
        acts["abc"]["contact"] = 3
        with self.assertRaisesRegex(ValueError, "description"):
            verify(state, proof, acts, {})

    def test_flags(self):
        self.assertTrue(all(a.get("marked") and not a["cleared"] for a in self.reopen(books()).values()))
        p = books()
        add(p, "Bank Reconciliation.csv", "Date,Reference,Account,Cleared\n2025-12-01,1,Checking,No\n")
        self.reject(p, "contradicts")
        p = spend()
        change(p, 1, "Credit,Description", "Credit,Description,Reconciled")
        change(p, 1, "100,,20\n", "100,,20,,Yes\n")
        self.assertTrue(self.reopen(p)["j5"].get("marked"))

    def test_qbo_edit(self):
        p = books()
        append(p, 0, "AR,Accounts Receivable,Receivable\n")
        p["files"].pop(2)
        change(p, 1, "Name,Num,Clr", "Name,Num,Clr,Transaction ID")
        for debit, credit in (("30,", ",30"), (",30", "30,"), ("20,", ",20")):
            append(p, 1, f"2026-02-02,Invoice,AR,{debit},Alpha,42,,INV\n"
                   f"2026-02-02,Invoice,Services,{credit},Alpha,42,,INV\n")
        change(p, 2, "Services,,100", "Services,,120\nAR,20,")
        acts = self.reopen(p)
        self.assertEqual(acts["INV"]["balance"], 2000)
        self.assertEqual(sum(a["detail"].get("revisionOf") == "INV" for a in acts.values()), 2)

    def test_qbo_advance(self):
        p = books()
        append(p, 0, "Prepayments,Other Current Asset,PrepaidExpenses\n")
        for i in (1, 2):
            append(p, i, "2026-02-02,Supplier Prepayment,Checking,,10,Mira,P1,\n"
                   "2026-02-02,Supplier Prepayment,Prepayments,10,,Mira,P1,\n")
        change(p, 3, "Checking,100,", "Checking,90,\nPrepayments,10,")
        row, = [a for a in self.reopen(p).values() if a["detail"].get("prepayment")]
        self.assertEqual((row["party"], row["detail"]["prepayment"]["remaining"]), ("Mira", "10.00"))

    def test_prepayment(self):
        p = credit("Prepayment", True)
        p["files"].pop()
        append(p, 0, "130,Prepayments,Current Asset\n")
        change(p, 1, "C1,200,10,", "C1,130,10,")
        change(p, 2, "200,,45", "200,,55\n130,10,")
        change(p, 4, ",55,49", ",55,55")
        change(p, 5, "-10,-4", "-10,-10")
        row = self.reopen(p)["j5"]
        self.assertEqual(row["party"], "Maple")
        self.assertEqual(row["detail"]["prepayment"]["remaining"], "10.00")
