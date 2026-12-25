"""Synthetic cross-provider checks for the manual import and recovery boundary."""
import base64
from contextlib import closing
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import archive
import import_review
import portable
import qbo_files
import qbo_migration
from qbo_files.test_files import fixture, upload
import xero_files
import xero_migration
from xero_files.test_files import example


class Manual(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "one.db")))

    def test_importers_start_independently(self):
        # A warm module cache can mask circular imports between shared readers.
        for name in ("preservation.intake", "qbo_files", "xero_files"):
            with self.subTest(module=name):
                subprocess.run([sys.executable, "-B", "-c", "import " + name],
                               cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)

    def test_same_name_does_not_authorize_a_different_company(self):
        for src, payload in [(qbo_files, fixture()), (xero_files, example())]:
            with self.subTest(provider=src.__name__):
                key, _ = src.save(self.db, payload)
                extra = dict(payload, capture=key, files=[upload("note.txt", b"extra")])
                for wrong in ("1234009", "A B", None, True, ["unexpected"]):
                    with self.assertRaises(ValueError):
                        src.save(self.db, dict(extra, companyId=wrong))
                if src is qbo_files:
                    with self.assertRaises(ValueError):
                        src.save(self.db, dict(extra, companyType="sandbox"))
                self.assertEqual(src.save(self.db, payload)[0], key)
                self.assertNotEqual(src.save(self.db, extra)[0], key)

    def test_appending_does_not_change_receipt_settings(self):
        for src, payload in [(qbo_files, fixture()), (xero_files, example())]:
            with self.subTest(provider=src.__name__):
                payload.update({"from": "2026-01-01", "through": "2026-12-31"})
                key, _ = src.save(self.db, payload)
                extra = dict(company=payload["company"], confirmed=True, capture=key,
                             files=[upload("note.txt", b"extra")])
                for change in (dict(through="2026-09-30"), dict(fiscalStartMonth=4),
                               dict(dateOrder="DMY"), dict(storageOnly=True)):
                    with self.assertRaises(ValueError):
                        src.save(self.db, {**extra, **change})
                self.assertNotEqual(src.save(self.db, extra)[0], key)

    def test_invalid_file_requests_fail_before_saving(self):
        for src, payload in [(qbo_files, fixture()), (xero_files, example())]:
            with self.subTest(provider=src.__name__):
                for invalid in (dict(companyId=True), dict(company=123),
                                dict(replaceOriginal=""), dict(replaceOriginal=[]),
                                dict(storageOnly="false"), dict(dateOrder="unknown")):
                    with self.assertRaises(ValueError):
                        src.save(self.db, dict(payload, **invalid))

    def test_period_contract_is_shared_before_storage_and_on_append(self):
        for src, make in ((qbo_files, fixture), (xero_files, example)):
            with self.subTest(provider=src.__name__):
                p = make()
                with closing(archive.connect(":memory:")) as fresh:
                    with self.assertRaisesRegex(ValueError, "saved import"):
                        src.save(fresh, dict(p, capture="1"*64))
                for invalid in (True, 20261231, [], "2026-02-30", "2026-W02-1"):
                    with self.assertRaisesRegex(ValueError, "calendar date"):
                        src.save(self.db, dict(p, through=invalid))
                dates = {"from": "2026-01-01", "through": "2026-12-31"}
                with self.assertRaisesRegex(ValueError, "dates"):
                    src.save(self.db, {**p, **dates, "from": "2027-01-01"})
                key, review = src.save(self.db, {**p, **dates})
                self.assertFalse(review.get("blocked"))
                compact = {k: v.replace("-", "") for k, v in dates.items()}
                self.assertEqual(src.save(self.db, {**p, **compact})[0], key)
                extra = dict(company=" "+p["company"]+" ", confirmed=True, capture=key,
                             files=[upload("note.txt", b"notes")])
                self.assertEqual(src.save(self.db, extra)[0], src.save(self.db, {**extra, **compact})[0])
                with self.assertRaisesRegex(ValueError, "reporting period"):
                    src.save(self.db, dict(extra, companyId="", dateOrder="DMY"))
                with self.assertRaises(ValueError):
                    src.save(self.db, dict(extra, fiscalStartMonth=True))
        p = example()
        key, _ = xero_files.save(self.db, p)
        for field in ("from", "through"):
            with self.assertRaisesRegex(ValueError, "reporting period"):
                xero_files.save(self.db, {**extra, "capture": key, field: dates[field]})

    def test_originals_only(self):
        for src, payload, download, convert in (
            (qbo_files, fixture(), qbo_files.original, qbo_migration.convert),
            (xero_files, example(), xero_files.download, xero_migration.translate),
        ):
            with self.subTest(provider=src.__name__):
                raws = {"foreign.qbw": b"opaque\0data", "bad.xlsx": b"broken", "bill.pdf": b"%PDF-1.7"}
                payload.update(storageOnly=True, currency="eur",
                               files=[upload(k, v) for k, v in raws.items()])
                key, review = src.save(self.db, payload)
                self.assertEqual(review["currency"], "EUR")
                self.assertEqual(key, src.save(self.db, payload)[0])
                self.assertEqual(import_review.review(self.db, key)["receipt"]["fileReview"], review)
                backup = io.BytesIO()
                portable.write_zip(self.db, key, backup)
                with closing(archive.connect(self.root / (src.__name__ + ".db"))) as other:
                    self.assertEqual(portable.import_zip(other, backup, key), key)
                    for row in review["originals"]:
                        data, headers = download(other, key, row["sha256"])
                        self.assertEqual(data, raws[row["name"]])
                        if row["name"].endswith("qbw"):
                            self.assertTrue(headers["Content-Disposition"].endswith(".bin"))
                    with self.assertRaises(ValueError):
                        convert(other, key)

    def test_qbo_fields_and_extra_files(self):
        payload = fixture()
        payload["files"].append(upload("Vendors.csv", b"Vendor,Email,Custom Field: Route\nABC,a@example.com,0005\n"))
        payload["files"].append(upload("unparsed.qbb", b"opaque bytes"))
        key, review = qbo_files.save(self.db, payload)
        self.assertEqual(review["customFields"][0]["name"], "Route")
        self.assertTrue(any(r["file"] == "unparsed.qbb" and r["kind"] == "Archive only" for r in review["reports"]))
        entities = qbo_migration.load(self.db, key)[2]
        self.assertIn("0005", [v["CustomField"][0]["StringValue"] for v in entities["Vendor"].values() if v.get("CustomField")])
        qbo_migration.convert(self.db, key)

    def test_xero_custom_and_applied(self):
        payload = example()
        for f in payload["files"]:
            old = base64.b64decode(f["data"])
            if f["name"] == "Invoices.csv":
                old = old.replace(b"AmountDue", b"AmountDue,Custom Field: Project").replace(b"125,100", b"125,100,0012")
            if f["name"] == "Journal.csv":
                old = old.replace(b"Debit,Credit", b"Debit,Credit,Applied To").replace(b"Payment,Maple,INV1,100,25,", b"Payment,Maple,RCPT1,100,25,,INV1").replace(b"Payment,Maple,INV1,110,,25", b"Payment,Maple,RCPT1,110,,25,INV1")
            f.update(upload(f["name"], old))
        key, review = xero_files.save(self.db, payload)
        self.assertNotIn("blocked", review)
        source = xero_migration.translate(self.db, key)[2]
        self.assertIn("RCPT1", [obj.get("PaymentRefNum") for group in source.values() if isinstance(group, dict) for obj in group.values() if isinstance(obj, dict)])
        self.assertEqual(next(iter(source["Invoice"].values()))["CustomField"][0]["StringValue"], "0012")

    def test_explicit_date_order_survives_reread(self):
        p = example()
        key, _ = xero_files.save(self.db, p)
        baseline = xero_migration.translate(self.db, key)
        for f in p["files"]:
            data = base64.b64decode(f["data"])
            f.update(upload(f["name"], data.replace(b"01/02/2026", b"02/01/2026").replace(b"01/15/2026", b"15/01/2026")))
        p["dateOrder"] = "DMY"
        key, review = xero_files.save(self.db, p)
        self.assertEqual(review["dateOrder"], "DMY")
        self.assertEqual(xero_migration.translate(self.db, key)[0], baseline[0])

    def test_duplicate_and_mixed_currencies(self):
        for save, p in [(qbo_files.save, fixture()), (xero_files.save, example())]:
            p["files"].append(dict(p["files"][0], name="other.zip"))
            with self.assertRaises(ValueError):
                save(self.db, p)
        p = example()
        p["files"][3] = upload("Invoices.csv", b"ContactName,InvoiceNumber,InvoiceDate,DueDate,Total,AmountDue,Currency\nMaple,INV1,01/02/2026,01/15/2026,125,100,EUR\n")
        with self.assertRaisesRegex(ValueError, "another currency"):
            xero_files.save(self.db, p)
        self.assertTrue(xero_files.save(self.db, dict(p, storageOnly=True))[1]["blocked"])

    def test_unmarked_vendor_field_and_old_parser(self):
        from qbo_files.reader import classify
        rows = [["Vendor", "Email", "Project Reference", "Phone"],
                ["ABC", "a@example.com", "0005", "123"]]
        self.assertNotIn("_custom", classify("Vendors.csv", rows, custom=1)[1][0])
        payload = fixture()
        payload["files"].append(upload("Vendors.csv", "\n".join(",".join(r) for r in rows).encode()))
        key, review = qbo_files.save(self.db, payload)
        self.assertEqual(review["customFields"], [
            dict(report="Vendor", name="Project Reference", values=1)])
        source = qbo_migration.load(self.db, key)[2]
        vendor = next(v for v in source["Vendor"].values() if v["Name"] == "ABC")
        self.assertEqual(vendor["CustomField"][0]["StringValue"], "0005")
        qbo_migration.convert(self.db, key)

    def test_xero_tracking_and_scoped_field_keys(self):
        import custom_fields
        from sqlalchemy import create_engine
        payload = example()
        for f in payload["files"]:
            if f["name"] == "Invoices.csv":
                raw = base64.b64decode(f["data"]).replace(
                    b"AmountDue", b"AmountDue,Project Ref,TrackingName1,TrackingOption1")
                f.update(upload(f["name"], raw.replace(b"125,100", b"125,100,0012,Region,West")))
        key, review = xero_files.save(self.db, payload)
        self.assertEqual({r["name"] for r in review["customFields"]}, {"Project Ref", "Region"})
        inv = next(iter(xero_migration.translate(self.db, key)[2]["Invoice"].values()))
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with engine.begin() as conn:
            custom_fields.install(conn)
            def read(obj, scope="Invoice"):
                return custom_fields.ImportFields(conn).read(scope, obj)
            first = read(inv)
            self.assertEqual({r["value"] for r in first.values()}, {"0012", "West"})
            self.assertEqual(first, read(inv))
            self.assertTrue(all(not r["print"] and r["fileSource"]["provider"] == "Xero"
                                for r in custom_fields.definitions(conn)))
            self.assertTrue(first.keys().isdisjoint(read(inv, "Bill")))
            for field in inv["CustomField"]:
                field["OwnBookOrigin"]["company"] = "another"
            self.assertTrue(first.keys().isdisjoint(read(inv)))

    def test_ambiguous_fields_require_review(self):
        from xero_files.reports import classify
        header = ["ContactName", "InvoiceNumber", "InvoiceDate", "Total", "AmountDue"]
        row = ["ABC", "1", "2026-01-01", "25", "25"]
        for names, values in [
            (["Route", "Custom Field: route"], ["A", "B"]),
            (["TrackingName1", "TrackingOption1"], ["", "West"]),
            (["Region", "TrackingName1", "TrackingOption1"], ["East", "Region", "West"]),
        ]:
            with self.assertRaisesRegex(ValueError, "unique"):
                classify("Invoices.csv", [header + names, row + values], custom=2)
