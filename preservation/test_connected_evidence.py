"""Exercise linked evidence through the manual capture, ZIP and working-book verification."""
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import operations
import qbo_files
import xero_files
from tests.generated_companies import FAULTS, exercise
from .test_import_audit import opened, open_report, statement
from .test_manual_integrity import append, books
from .test_migration_checks import add, change, example, fixture, split


def line(p, columns, values, index=3):
    old = "125,100" if index == 3 else "55,55"
    change(p, index, "AmountDue", "AmountDue," + columns)
    change(p, index, old, old + "," + values)
    return p


def catalog(p, reverse=False):
    qbo = p["company"] != "Maple Demo"
    if qbo:
        title = "Products and Services 2.csv"
        header = "Product/Service,Type,Income Account,Sales Price,Taxable,SKU"
        rows = ["Consult,Service,Consulting income,125,Yes,00097", "consult,Service,Consulting income,225,No,00098"]
    else:
        title = "Items.csv"
        header = "ItemCode,ItemName,SalesAccount,SalesUnitPrice,SalesTaxRate"
        rows = ["00097,Consult,400,125,Sales Tax", "00098,Consult,400,225,No Sales Tax"]
    add(p, title, "\n".join([header, *(rows[::-1] if reverse else rows)]) + "\n")
    return p


class Connected(TestCase):
    def reject(self, payload, reason):
        with self.assertRaisesRegex(ValueError, reason):
            opened(payload)

    def test_payment_evidence(self):
        for field, value in (("Applied To", "INV-1043"), ("Payment No", "PMT-76"),
                             ("Customer", "Willow Partners"), ("Date", "2025-12-05"), (None, None)):
            with self.subTest(column=field):
                p = fixture()
                values = {"Payment No":"PMT-77", "Applied To":"INV-1042", "Amount Applied":"3000",
                          "Payment ID":"T104", "Target ID":"T102", "Customer":"Juniper Studio", "Date":"2026-12-05"}
                if field:
                    values[field] = value
                change(p, 2, "Payment No,Applied To,Amount Applied\nPMT-77,INV-1042,3000",
                       ",".join(values) + "\n" + ",".join(values.values()))
                if field:
                    self.reject(p, "conflicting payment")
                else:
                    opened(p)

    def test_secondary_references(self):
        for field, value in (("Invoice ID", "T106"), ("Customer ID", "BAD"), ("Invoice No", "INV-1043")):
            p = open_report()
            change(p, -1, "Due Date", "Due Date," + field)
            change(p, -1, "3000,2026-12-25", "3000,2026-12-25," + value)
            self.reject(p, "unique open invoice|Customer ID|conflicting document")
        for cols, row in (("Payment ID,Target ID,Amount", "T104,T102,3000"),
                          ("Payment No,Target ID,Amount Applied", "PMT-77,T102,3000")):
            p = fixture()
            change(p, 2, "Payment No,Applied To,Amount Applied\nPMT-77,INV-1042,3000", cols + "\n" + row)
            opened(p)
        p = line(example(), "InvoiceID", "0001")
        change(p, 1, "Debit,Credit", "Debit,Credit,InvoiceID")
        change(p, 1, "INV1,110,,25", "INV1,110,,25,0002")
        self.reject(p, "allocation target ID")
        p = line(example(), "AccountCode,LineAmount,TaxAmount,TotalTax", "400,125,0,45")
        self.reject(p, "tax total")

    def test_allocation_evidence(self):
        p = split(explicit=True)
        change(p, 3, "AmountDue", "AmountDue,InvoiceID")
        change(p, 3, "125,115", "125,115,01")
        change(p, 3, ",15,0", ",15,0,02")
        change(p, -1, "Amount Applied", "Amount Applied,Target ID")
        change(p, -1, "INV1,10", "INV1,10,01")
        change(p, -1, "INV2,15", "INV2,15,02")
        opened(p)
        change(p, -1, "INV2,15,02", "INV2,15,01")
        self.reject(p, "allocation target ID")

    def test_line_arithmetic(self):
        for index, gross in ((3, 125), (4, 55)):
            for rate, qty, price in ((0, 2, gross/2), (50, 2, gross)):
                p = line(example(), "AccountCode,Quantity,UnitAmount,LineAmount,TaxAmount,DiscountRate",
                         f"{400 if index == 3 else 500},{qty},{price},{gross},0,{rate}", index)
                opened(p)
                change(p, index, f",{qty},{price},", f",10,{price},")
                self.reject(p, "quantity")
        p = open_report()
        change(p, -1, "Due Date", "Due Date,Qty,Rate,LineAmount")
        change(p, -1, "1500,3000,2026-12-25", "1500,3000,2026-12-25,2,2250,4500")
        opened(p)
        change(p, -1, ",2,2250,", ",2,2200,")
        self.reject(p, "quantity")

    def test_tax_account_with_balanced_trial(self):
        p = line(example(), "AccountCode,LineAmount,TaxAmount", "400,105,20")
        change(p, 1, "INV1,400,,125", "INV1,400,,105\n2,01/02/2026,Receivable Invoice,Maple,INV1,500,,20")
        change(p, 2, "400,,125", "400,,105")
        change(p, 2, "500,55,", "500,35,")
        self.reject(p, "tax posted")
        change(p, 1, "INV1,500,,20", "INV1,210,,20")
        append(p, 0, "210,Sales Tax Payable,Current Liability\n")
        change(p, 2, "500,35,", "500,55,\n210,,20")
        opened(p)
        change(p, 0, "Sales Tax Payable", "Other Payables")
        self.reject(p, "tax posted")

    def test_history(self):
        for make, opening, ref, txn in ((example, 200, "INV1", "2026-01-02"), (books, 75, "2", "2026-02-01")):
            p = statement(make, opening)
            p["through"] = "2026-05-31"
            append(p, -1, f"{txn},{ref},Checking,Yes,{opening+25},2026-04-30\n"
                          f"{txn},{ref},Checking,No,{opening},2026-03-31\n")
            state = opened(p)
            self.assertEqual(sorted(s["closing"] for s in state["statements"]),
                             [100*opening, 100*opening, 100*(opening+25)])
            self.assertEqual(sum(bool(a["cleared"]) for a in state["acts"]), 2)
            append(p, -1, f"{txn},{ref},Checking,No,{opening+25},2026-05-31\n")
            self.reject(p, "contradicts")

    def test_directory_order(self):
        for make in (fixture, example):
            results = []
            for reverse in (False, True):
                p = catalog(make(), reverse)
                add(p, "Contacts.csv" if make == example else "Vendors.csv",
                    ("ContactName" if make == example else "Vendor") +
                    ",Email,Phone\nTotal,a@example.com,00004\nTotal for Less,b@example.com,00005\n")
                state = opened(p)
                people = {r["name"]:r["phone"] for r in state["contacts"]}
                self.assertEqual((people["Total"], people["Total for Less"]), ("00004", "00005"))
                rows = {r["sku"]:(r["name"], Decimal(r["rate"]),r["taxable"])
                        for r in state["products"] if r.get("sku")}
                self.assertEqual((rows["00097"][1:], rows["00098"][1:]), ((125, True), (225, False)))
                results.append(rows)
            self.assertEqual(*results)

    def test_product_identifiers_across_reports(self):
        from tests.generated_companies import generate, roundtrip
        from tests.mutations import bundle, catalog_keys

        for provider in (qbo_files, xero_files):
            for seed, defect in enumerate((None, None, None, "id", "sku", "reuse"), 73110):
                with self.subTest(provider=provider.__name__, seed=seed, defect=defect):
                    p, _, _ = generate(provider, seed, "clean_shuffled")
                    catalog_keys(p, provider is xero_files, seed, defect)
                    bundle(p, seed)
                    if defect:
                        with self.assertRaisesRegex(ValueError, "conflicting Product ID|conflicting SKU|reuses a product ID"):
                            roundtrip(provider, p)
                        continue
                    state = roundtrip(provider, p)
                    rooms = {r["sku"]: f["value"] for r in state["products"]
                             for f in r.get("custom", {}).values() if f["label"] == "Stock room"}
                    self.assertEqual(rooms, {f"00{i}": f"Room 00{i}" for i in range(3)})

    def test_quickbooks_products_without_skus(self):
        results = []
        for reverse in (False, True):
            p = catalog(open_report(), reverse)
            change(p, -1, "SKU", "Product ID")
            change(p, -1, "consult,Service", "Consult,Service")
            add(p, "Rooms.csv", "Item ID,Room\n00098,West\n00097,East\n")
            products = opened(p)["products"]
            rooms = {f["value"]: (Decimal(r["rate"]), r["name"]) for r in products
                     for f in r.get("custom", {}).values() if f["label"] == "Room"}
            self.assertEqual({k: v[0] for k, v in rooms.items()}, {"West": 225, "East": 125})
            results.append(rooms)
        self.assertEqual(*results)

    def test_document_product_keys(self):
        def sample(make, heading, value, index=3):
            p = catalog(make())
            if make == example:
                change(p, -1, "SalesTaxRate", "SalesTaxRate,Product ID")
                change(p, -1, ",Sales Tax", ",Sales Tax,001")
                change(p, -1, ",No Sales Tax", ",No Sales Tax,002")
                return line(p, "AccountCode,LineAmount," + heading,
                            ("400,125," if index == 3 else "500,55,") + value, index)
            change(p, -1, ",SKU", ",SKU,Product ID")
            change(p, -1, ",00097", ",00097,001")
            change(p, -1, ",00098", ",00098,002")
            change(p, -2, "Due Date", "Due Date," + heading)
            change(p, -2, "2026-12-25", "2026-12-25," + value)
            return p

        for make in (example, open_report):
            self.reject(sample(make, "Item Code,Product ID", "00097,002"), "conflicting product ID")
            self.reject(sample(make, "SKU,Item Code", "00098,00097"), "conflicting SKU")
            self.reject(sample(make, "Item ID", "999"), "missing product ID")
            self.assertTrue(opened(sample(make, "SKU,Product ID", "00098,002"))["acts"])

        for heading, value, index in (("Item ID", "001", 3), ("SKU", "00097", 4)):
            state = opened(sample(example, heading, value, index))
            kind = "Invoice" if index == 3 else "Bill"
            act = next(a for a in state["acts"] if a["kind"] == kind)
            product = next(p for p in state["products"] if p["sku"] == "00097")
            self.assertEqual(act["detail"]["items"][0]["product"], product["id"])

    def test_legacy_catalog_replay(self):
        from .test_import_audit import roundtrip
        from tests.generated_companies import generate
        from tests.mutations import catalog_keys

        for provider in (qbo_files, xero_files):
            p, _, _ = generate(provider, 73111, "clean_shuffled")
            catalog_keys(p, provider is xero_files, 73110 if provider is xero_files else 73111, "sku")
            save = provider.save

            def previous_save(*args, **kwargs):
                with patch("preservation.integrity.CONNECTION_VERSION", 9):
                    return save(*args, **kwargs)

            with patch.object(provider, "save", previous_save):
                self.assertEqual(len(roundtrip(provider, p)["products"]), 3)
            with self.assertRaisesRegex(ValueError, "conflicting SKU"):
                roundtrip(provider, p)

    def test_catalog_precision(self):
        for make in (fixture, example):
            p = catalog(make())
            change(p, -1, ",125,", ",125.0625,")
            change(p, -1, ",225,", ",,")
            items = {r.get("sku"):Decimal(r["rate"]) for r in opened(p)["products"]}
            self.assertEqual((items["00097"], items["00098"]), (Decimal("125.0625"), 0))
            change(p, -1, ",125.0625,", ",12wrong,")
            self.reject(p, "unit price")
            change(p, -1, ",12wrong,", ",12.12345,")
            self.reject(p, "four decimal")

    def test_catalog_evidence(self):
        p = line(catalog(example()), "AccountCode,LineAmount,ItemCode", "400,125,00097")
        state = opened(p)
        invoice = next(a for a in state["acts"] if a["kind"] == "Invoice")
        self.assertEqual(invoice["detail"]["items"][0]["product"],
                         next(r["id"] for r in state["products"] if r["sku"] == "00097"))
        change(p, 3, "00097", "00096")
        self.reject(p, "missing product code")

    def test_source_id(self):
        p = line(line(example(), "InvoiceID", "0001"), "InvoiceID", "0002", 4)
        state = opened(p)
        self.assertEqual({a["ref"]:a["detail"]["sourceInvoiceId"] for a in state["acts"]
                          if a["kind"] in ("Invoice", "Bill")}, {"INV1":"0001", "B1":"0002"})
        snapshot = operations.snapshot
        def damaged(*args, **kwargs):
            state = snapshot(*args, **kwargs)
            next(a for a in state["acts"] if a["kind"] == "Bill")["detail"].pop("sourceInvoiceId", None)
            return state
        with patch.object(operations, "snapshot", damaged):
            self.reject(p, "source document ID")
        change(p, 4, "0002", "0001")
        self.reject(p, "reuses a document ID")


class PairedCases(TestCase):
    def test_every_mode(self):
        for provider in (qbo_files, xero_files):
            for fault, reason in FAULTS.items():
                with self.subTest(provider=provider.__name__, fault=fault):
                    self.assertEqual(exercise(provider, 981248, fault), "rejected" if reason else "restored")
