"""Offline Xero line exports through capture, portable restore and working-book creation."""
import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import archive
import import_review
import operations
import portable
import xero_migration
from qbo_files.test_files import upload
from tests.test_xero_migration import fixture, store
from . import save
from .test_files import example


HEADER = ("ContactName,InvoiceNumber,InvoiceDate,DueDate,Total,InvoiceAmountDue,"
          "LineItemID,Description,LineAmount,TaxAmount,TrackingName1,TrackingOption1,Route\n")
SALES = ("Maple,INV1,01/02/2026,01/15/2026,125,100,a,Design,70,5,Region,West,001\n"
         "Maple,INV1,01/02/2026,01/15/2026,125,100,b,Build,50,0,Region,East,002\n")
BILLS = ("Maple,B1,01/02/2026,01/15/2026,55,55,c,Tools,25,0,Region,North,003\n"
         "Maple,B1,,,,,d,Parts,30,0,Region,South,004\n")


def payload(sales=SALES):
    p = example()
    p["files"][3:] = [upload("Invoices.csv", (HEADER + sales).encode()),
                      upload("Bills.csv", (HEADER + BILLS).encode())]
    return p


class DocumentLines(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "source.db")))

    def test_restore_and_open(self):
        # The original gross-only posting cannot prove the separate five-dollar tax.
        from preservation.test_migration_checks import change
        from preservation.test_manual_integrity import append
        p = payload()
        self.assertIn("tax posted", save(self.db, p)[1]["blocked"])
        change(p, 1, "INV1,400,,125", "INV1,400,,120\n2,01/02/2026,Receivable Invoice,Maple,INV1,210,,5")
        append(p, 0, "210,Sales Tax Payable,Current Liability\n")
        change(p, 2, "400,,125", "400,,120\n210,,5")
        key, review = save(self.db, p)
        self.assertNotIn("blocked", review)
        self.assertEqual([f["values"] for f in review["customFields"]], [2] * 4)
        buf = io.BytesIO()
        portable.write_zip(self.db, key, buf)
        with closing(archive.connect(self.root / "restore.db")) as dest:
            self.assertEqual(portable.import_zip(dest, buf, key), key)
            import_review.verify_workspace(dest, key, self.root)
            snapshot = dest.execute("SELECT id FROM sources").fetchone()[0]
            controls, _ = archive.read(dest, snapshot)
            uid = operations.initialize(self.root, "Recovered", preview=True,
                                        source=(dest, snapshot, controls["xero"]["roles"]))
            state = operations.snapshot(self.root / (uid + ".sqlite"), controls["from"], controls["through"])
            docs = [a["detail"] for a in state["acts"] if a["kind"] in ("Invoice", "Bill")]
            self.assertEqual(len(docs), 2)
            by_ref = {a["sourceRef"]: a for a in docs}
            for ref, expected in [("INV1", ["West", "001", "East", "002"]),
                                  ("B1", ["North", "003", "South", "004"])]:
                doc = by_ref[ref]
                self.assertEqual([f["value"] for f in doc["sourceLineFields"]], expected)
                first, second = doc["sourceLines"]
                self.assertEqual(set(first["OwnBookFields"]), set(second["OwnBookFields"]))
                self.assertFalse(doc.get("custom"))
            self.assertEqual([i["amount"] for i in by_ref["INV1"]["items"]], ["70.00", "50.00", "5.00"])

    def test_reject_conflicts(self):
        for sales, message in [(SALES.replace(",b,", ",a,"), "duplicate line"),
                               (SALES.replace("100,b", "90,b"), "conflicting open"),
                               (SALES.replace("Build,50", "Build,40"), "line amounts")]:
            with self.subTest(message=message):
                _, review = save(self.db, payload(sales))
                self.assertIn(message, review["blocked"])
        p = payload()
        p["files"].append(upload("Invoices2.csv", (HEADER + SALES.replace("East", "North")).encode()))
        self.assertIn("overlapping", save(self.db, p)[1]["blocked"])

    def test_connected_category_ids(self):
        rows = fixture()
        rows["invoices"][0]["LineItems"] = [
            dict(LineItemID="L1", Tracking=[dict(Name="Team", Option="Green",
                 TrackingCategoryID="C1", TrackingOptionID="O1")])]
        key = store(self.db, self.root / "api", rows)
        docs = xero_migration.translate(self.db, key)[2]
        line = next(d for k in ("Invoice", "Bill") for d in docs[k].values() if "Line" in d)["Line"][0]
        self.assertEqual(line["CustomField"][0]["DefinitionId"], "C1")
        self.assertEqual(line["Tracking"][0]["TrackingOptionID"], "O1")

    def test_tracking_ids_and_non_overlapping_files(self):
        from .reports import read
        from .document_lines import documents, source_lines
        header = HEADER.strip() + ",TrackingCategoryID1,TrackingOptionID1\n"
        content = header + "".join(row + ",C1,O" + str(i) + "\n"
                                   for i, row in enumerate(SALES.splitlines()))
        groups, _ = read([("Invoices.csv", content.encode()),
                          ("Invoices2.csv", content.replace("INV1", "INV2").encode())], custom=3)
        docs = list(documents(groups["Invoices"]))
        self.assertEqual(len(docs), 2)
        lines = source_lines(docs[0]["_lines"], dict(manualFields=3, tenantId="tenant"))
        self.assertEqual([r["Tracking"][0]["TrackingOptionID"] for r in lines], ["O0", "O1"])
        self.assertEqual(lines[1]["CustomField"][0]["DefinitionId"], "C1")
