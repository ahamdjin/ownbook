"""Exercise one posting contract through both file providers and local commands."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import ledger_views
import operations
import qbo_files
import xero_files
from preservation.test_import_audit import roundtrip
from preservation.test_migration_checks import add


def export(provider, day):
    p = dict(company="Parity", companyId="101", confirmed=True, files=[],
             through=day, **{"from": day[:4] + "-01-01"})
    if provider is xero_files:
        add(p, "Chart of Accounts.csv", "Code,Name,Type\n100,Checking,Bank\n"
            "110,Accounts receivable,Current Asset\n400,Service revenue,Revenue\n")
        add(p, "Invoices.csv", "ContactName,InvoiceNumber,InvoiceDate,DueDate,Total,AmountDue,AccountCode,LineAmount\n"
            f"Atlas,INV1,{day},{day},120,80,400,120\n")
        add(p, "Journal.csv", "Journal ID,Date,Source,Contact,Reference,Account Code,Debit,Credit\n"
            f"1,{day},Receivable Invoice,Atlas,INV1,110,120,\n1,{day},Receivable Invoice,Atlas,INV1,400,,120\n"
            f"2,{day},Receivable Payment,Atlas,INV1,100,40,\n2,{day},Receivable Payment,Atlas,INV1,110,,40\n")
        add(p, "Trial Balance.csv", "Account Code,Debit,Credit\n100,40,\n110,80,\n400,,120\n")
    else:
        p["companyType"] = "sandbox"
        add(p, "Account List.csv", "Account,Type\nChecking,Bank\nAccounts receivable,Accounts Receivable\n"
            "Service revenue,Income\n")
        add(p, "Open Invoices.csv", f"Num,Amount,Open Balance,Amount Paid,Due Date\nINV1,120,80,40,{day}\n")
        add(p, "Payments.csv", "Payment No,Applied To,Amount Applied\nR1,INV1,40\n")
        add(p, "Journal.csv", "Transaction ID,Date,Transaction Type,Name,Num,Account,Debit,Credit\n"
            f"T1,{day},Invoice,Atlas,INV1,Accounts receivable,120,\nT1,{day},Invoice,Atlas,INV1,Service revenue,,120\n"
            f"T2,{day},Payment,Atlas,R1,Checking,40,\nT2,{day},Payment,Atlas,R1,Accounts receivable,,40\n")
        add(p, "Trial Balance.csv", "Account,Debit,Credit\nChecking,40,\nAccounts receivable,80,\nService revenue,,120\n")
    return p


class PostingParity(TestCase):
    def check_book(self, path):
        operations.check(path)
        state = operations.snapshot(path)
        self.assertEqual(len(state["acts"]), 2)
        acts = {a["kind"]: a for a in state["acts"]}
        invoice, receipt = acts["Invoice"], acts["Receipt"]
        self.assertEqual((invoice["total"], invoice["balance"]), (12000, 8000))
        self.assertEqual((receipt["total"], receipt["balance"]), (4000, 0))
        self.assertEqual(invoice["contact"], receipt["contact"])
        for a, b in [(receipt, invoice), (invoice, receipt)]:
            self.assertEqual([(l["id"], l["amount"]) for l in a["links"]], [(b["id"], 4000)])
        report = state["reports"]
        self.assertEqual(report["pl"]["Income"], 12000)
        self.assertEqual(report["cash"]["closing"], 4000)
        self.assertEqual(report["cash"]["operating"], 4000)
        views = ledger_views.project(path.stem, state)
        self.assertEqual(len(views["ledgerBankLines"]), 1)
        self.assertEqual(len(views["transactions"]), 2)
        self.assertEqual(views, ledger_views.project(path.stem, operations.snapshot(path)))
        return sorted((r["entryKind"], r["paymentState"], r["amount"], r["balance"],
                       r["moneyIn"], r["moneyOut"]) for r in views["transactions"])

    def test_invoice_and_partial_receipt(self):
        if operations.te.enabled() and not operations.te.TEST:
            self.skipTest("Use benchmarks/isolated_tryton.py for native posting")
        day = date.today().isoformat()
        folder = Path(self.enterContext(TemporaryDirectory()))
        key = operations.initialize(folder, "Manual")
        path = folder / (key + ".sqlite")
        accounts = {r["name"]: r["id"] for r in operations.snapshot(path)["accounts"]}
        customer = operations.mutate(path, dict(op="invoiceCustomer", request="customer",
                                               name="Atlas", version=0))
        invoice = operations.mutate(path, dict(op="post", request="invoice", version=1, kind="Invoice",
            contact=customer, day=day, due=day, items=[dict(account=accounts["Service revenue"], amount="120")]))
        payment = dict(op="post", request="receipt", version=2, kind="Receipt", contact=customer,
                       bank=accounts["Checking"], day=day, amount="40", allocations=[dict(id=invoice, amount="40")])
        first = operations.mutate(path, payment)
        self.assertEqual(operations.mutate(path, payment), first)
        expected = self.check_book(path)
        for provider in (qbo_files, xero_files):
            with self.subTest(provider=provider.__name__):
                actual = roundtrip(provider, export(provider, day), self.check_book, writable=True)
                self.assertEqual(actual, expected)
