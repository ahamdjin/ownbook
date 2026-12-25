"""Original USD test books with extra catalog, classification and routing evidence."""
from unittest import TestCase

import ledger_views
from .test_connected_evidence import catalog, open_report, change, add, opened, line
from .test_manual_integrity import spend, append, books


def enriched(x):
    p = catalog(spend() if x else open_report())
    if x:
        append(p, 1, "6,01/10/2026,Receive Money,Maple,SR-06,100,35,,Direct sale\n"
                     "6,01/10/2026,Receive Money,Maple,SR-06,400,,35,Direct sale\n")
        change(p, 2, "100,205,", "100,240,")
        change(p, 2, "400,,125", "400,,160")
        change(p, -1, "SalesTaxRate", "SalesTaxRate,Item ID")
        change(p, -1, ",Sales Tax", ",Sales Tax,00001")
        change(p, -1, ",No Sales Tax", ",No Sales Tax,00002")
        line(p, "AccountCode,LineAmount,Product ID,TrackingName1,TrackingOption1,TrackingCategoryID1,TrackingOptionID1,Field One", "400,125,00002,Activity/Workstream,Onsite consultancy,CAT01,OPT01,000004")
        line(p, "AccountCode,LineAmount,SKU,Field One", "500,55,00097,000007", 4)
    else:
        change(p, -1, "consult,Service", "Consult,Service")
        change(p, -1, ",SKU", ",SKU,Item ID")
        change(p, -1, ",00097", ",00097,00001")
        change(p, -1, ",00098", ",00098,00002")
        change(p, -2, "Due Date", "Due Date,Field One")
        change(p, -2, "3000,2026-12-25", "3000,2026-12-25,my custom value")
        change(p, -2, "2350,0,2026-12-25\n", "2350,0,2026-12-25,000004\n")
    add(p, "Warehouse.csv", "Product ID,Field One\n00002,000008\n00001,000009\n")
    return p


# Independent controls from the two fixture journals. Amounts are cents.
QBO = {
    ("Invoice", "INV-1042"): ("Juniper Studio", 450000, 150000),
    ("Invoice", "INV-1043"): ("Willow Partners", 235000, 235000),
    ("Bill", "B-138"): ("Cedar Office", 95000, 95000),
    ("Expense", "EXP-42"): ("Fieldwork Co", 140000, 0),
    ("Receipt", "PMT-77"): ("Juniper Studio", 300000, 0),
    ("Imported", "DEP-01"): (None, 1200000, 0),
}
XERO = {
    ("Invoice", "INV1"): ("Maple", 12500, 10000),
    ("Bill", "B1"): ("Maple", 5500, 5500),
    ("Receipt", "INV1"): ("Maple", 2500, 0),
    ("Expense", "SP-09"): ("Blue Window Co", 2000, 0),
    ("Sale", "SR-06"): ("Maple", 3500, 0),
    ("Imported", "1"): (None, 20000, 0),
}


def check_book(test, state, xero):
    expected = XERO if xero else QBO
    acts = {(a["kind"], a["ref"]): a for a in state["acts"]}
    test.assertEqual(len(state["acts"]), len(expected))
    test.assertEqual({k: (a["party"], a["total"], a["balance"]) for k, a in acts.items()}, expected)
    native = ledger_views.project("isolated", state)["transactions"]
    test.assertCountEqual([(a["entryKind"], a["name"]) for a in native], list(expected))
    invoice = acts["Invoice", "INV1" if xero else "INV-1042"]
    receipt = acts["Receipt", "INV1" if xero else "PMT-77"]
    test.assertEqual([(r["id"], r["amount"]) for r in receipt["links"]],
                     [(invoice["id"], receipt["total"])])
    test.assertEqual(invoice["contact"], receipt["contact"])
    specs = {f["id"]: f for f in state["customFields"]}

    def field(fields, scope, value, name="Field One"):
        [(key, f)] = [(k, v) for k, v in fields.items() if v["label"] == name]
        spec = specs[key]
        test.assertEqual((spec["type"], spec["kinds"], spec["print"]), ("Text", [scope], False))
        test.assertEqual((f["sourceType"], f["value"], f["print"]), ("StringType", value, False))
        return f

    products = {p["sku"]: p for p in state["products"] if p.get("sku")}
    for sku, code in (("00097", "000009"), ("00098", "000008")):
        field(products[sku]["custom"], "Item", code)
    if xero:
        for kind, ref, sku, value in (("Invoice", "INV1", "00098", "000004"),
                                      ("Bill", "B1", "00097", "000007")):
            detail = acts[kind, ref]["detail"]
            test.assertEqual(detail["items"][0]["product"], products[sku]["id"])
            fields = detail["sourceLines"][0]["OwnBookFields"]
            field(fields, kind, value)
            if kind == "Invoice":
                track = field(fields, kind, "Onsite consultancy", "Activity/Workstream")
                test.assertEqual((track["definition"], track["trackingOptionId"]), ("CAT01", "OPT01"))
    else:
        field(invoice["detail"]["custom"], "Invoice", "my custom value")
        field(acts["Invoice", "INV-1043"]["detail"]["custom"], "Invoice", "000004")
    # Compare ordinary dictionaries. Counter treats a missing key as zero,
    # but an absent cash flow section is undefined in the browser.
    test.assertEqual(dict(state["reports"]["cash"]), {
        "opening": 0, "operating": 4000 if xero else 160000, "investing": 0,
        "financing": 20000 if xero else 1200000, "closing": 24000 if xero else 1360000,
    })
    trial = {a["name"]: a["net"] for a in state["reports"]["trial"] if a["net"]}
    test.assertEqual(trial, {
        "Checking": 24000, "Capital": -20000, "Fees": 7500, "Services": -16000,
        "Accounts Receivable": 10000, "Accounts Payable": -5500,
    } if xero else {
        "Checking": 1360000, "Owner equity": -1200000, "Equipment": 90000,
        "Consulting income": -685000, "Freight": 5000, "Rent": 140000,
        "Accounts receivable": 385000, "Accounts payable": -95000,
    })


class Destinations(TestCase):
    def test_tabs_and_links_after_restore(self):
        for xero in (False, True):
            with self.subTest(xero=xero):
                check_book(self, opened(enriched(xero)), xero)

    def test_cash_direction_requires_evidence(self):
        from operations import imported_activity_kind
        for source, role, amount, expected in (
            ("receivemoney", "EQUITY", 200, "Imported"),
            ("receivemoney", "OPERATING_REVENUE", -200, "Imported"),
            ("spendmoney", "BANK", -200, "Imported"),
            ("spendmoney", "OPERATING_EXPENSE", 200, "Imported"),
            ("spendmoney", "OPERATING_EXPENSE", -200, "Expense"),
            ("receivemoney", "OPERATING_REVENUE", 200, "Sale"),
            (None, "OPERATING_EXPENSE", -200, "Imported"),
        ):
            with self.subTest(source=source, role=role, amount=amount):
                accounts = {1: {"role": "BANK"}, 2: {"role": role}}
                entry = dict(imported=True, kind="Imported",
                             detail=dict(sourceEntity="JournalEntry", cashSource=source),
                             lines=[dict(account=1, value=amount), dict(account=2, value=-amount)])
                self.assertEqual(imported_activity_kind(entry, accounts), expected)
                entry["detail"] = dict(sourceEntity="Purchase", prepayment=True)
                self.assertEqual(imported_activity_kind(entry, accounts), "Imported")
                entry["detail"] = dict(sourceEntity="Purchase")
                if amount > 0:
                    self.assertEqual(imported_activity_kind(entry, accounts), "Imported")

    def test_receipts_are_distinct_from_deposits(self):
        p = books()
        for i in (1, 2):
            change(p, i, "Deposit", "Sales Receipt")
        self.assertEqual([a["kind"] for a in opened(p)["acts"]], ["Sale", "Sale"])
        self.assertEqual([a["kind"] for a in opened(books())["acts"]], ["Imported", "Imported"])

