"""Manual report recovery from both providers, without a connected account."""
import base64
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from openpyxl import Workbook

import archive
import import_review
import operations
import portable
import qbo_files
import qbo_migration
import xero_files
import xero_migration
from preservation.report_fields import inspect
from qbo_files.test_files import fixture, upload
from xero_files.test_files import example


class ReportFields(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "source.db")))

    def test_nested_expansion_never_retargets_old_row_edits(self):
        from .report_fields import indexed_tables, row_id

        inner, outer = io.BytesIO(), io.BytesIO()
        with zipfile.ZipFile(inner, "w") as z:
            for name in ("A.csv", "B.csv"):
                z.writestr(name, b"Code,Note\nA,001\n")
        with zipfile.ZipFile(outer, "w") as z:
            z.writestr("Inner.zip", inner.getvalue())
            z.writestr("Routes.csv", b"Code,Note\nB,002\n")

        def keys(version):
            meta = {"connectionVersion": version, "realm": "123"}
            files = [("All.zip", outer.getvalue())]
            return {title: row_id(meta, origin, 1)
                    for title, _, origin in indexed_tables(files, True, meta=meta)}

        old, new = keys(6), keys(7)
        self.assertEqual(new["Routes.csv"], old["Routes.csv"])
        self.assertEqual(len(set(new.values())), 3)
        self.assertNotIn(old["Inner.zip"], new.values())

    def test_nested_review_reconciliation_and_portable_restore(self):
        from .reconciliation import ledger
        from tests.generated_companies import generate
        for provider in (qbo_files, xero_files):
            with self.subTest(provider=provider.__name__):
                p = generate(provider, 4, "clean_bundle")[0]
                key, review = provider.save(self.db, p)
                self.assertFalse(review.get("blocked"))
                repo = import_review.provider(self.db, key)
                index = next(i for i, row in enumerate(review["reports"]) if row["kind"] == "Journal")
                record = inspect(self.db, key, repo, index)
                self.assertIn("Financials.zip/", record["file"])
                self.assertTrue(record["records"])
                buf = io.BytesIO()
                portable.write_zip(self.db, key, buf)
                with closing(archive.connect(":memory:")) as restored:
                    portable.import_zip(restored, buf, key)
                    self.assertEqual(inspect(restored, key, repo, index), record)
                    audit = json.loads("".join(ledger(restored, key, repo)))
                    by_id = {r["id"]: r["values"] for r in audit["sourceRows"]}
                    for row in record["records"]:
                        self.assertEqual(by_id[row["id"]], row["values"])

    def test_same_upload_different_companies(self):
        for provider, data in [(qbo_files, fixture()), (xero_files, example())]:
            data["files"].append(upload("Extra.csv", b"Route,Team\n0001,A\n"))

            def capture(company):
                key, review = provider.save(self.db, dict(data, companyId=company))
                idx = next(i for i, r in enumerate(review["reports"]) if r["file"] == "Extra.csv")
                info = inspect(self.db, key, import_review.provider(self.db, key), idx)
                self.assertEqual(info["fields"], review["reports"][idx]["table"]["fields"])
                return info["fields"][0]["id"], info["records"][0]["id"]

            first = capture("123456")
            self.assertEqual(first, capture("123456"))
            second = capture("654321")
            self.assertNotEqual(first[0], second[0])
            self.assertNotEqual(first[1], second[1])

    def test_link_and_restore(self):
        for provider, data, source_id in [(qbo_files, fixture(), "T102"), (xero_files, example(), "I010")]:
            with self.subTest(provider=provider.__name__):
                if provider is xero_files:
                    f = data["files"][3]
                    raw = base64.b64decode(f["data"]).replace(b"AmountDue", b"AmountDue,InvoiceID").replace(b"125,100", b"125,100,I010")
                    f.update(upload(f["name"], raw))
                data["files"].append(upload("Dispatch.csv", (
                    "InvoiceID,Route,Route,,Empty\n"
                    f"{source_id},0002,0003,West,\n{source_id},0010,0020,East,\nmissing,10,20,Other,\n"
                ).encode()))
                key, review = provider.save(self.db, data)
                self.assertNotIn("blocked", review)
                idx = next(i for i, r in enumerate(review["reports"]) if r["file"] == "Dispatch.csv")
                self.assertEqual(review["reportLinks"], [dict(report=idx,linked=2,unmatched=1)])
                repo = import_review.provider(self.db, key)
                info = inspect(self.db, key, repo, idx)
                self.assertEqual(len({f["id"] for f in info["fields"]}), 5)
                self.assertEqual(info["fields"][4]["populated"], 0)
                self.assertEqual(info["records"][0]["values"][1], "0002")
                buf = io.BytesIO()
                portable.write_zip(self.db, key, buf)
                with closing(archive.connect(self.root / (source_id+".db"))) as db:
                    portable.import_zip(db, buf, key)
                    self.assertEqual(inspect(db,key,repo,idx), info)
                    import_review.verify_workspace(db, key, self.root)
                    snapshot = db.execute("SELECT id FROM sources").fetchone()[0]
                    controls, _ = archive.read(db, snapshot)
                    roles = controls["xero" if provider is xero_files else "qbo"]["roles"]
                    uid = operations.initialize(self.root, "Recovered", preview=True, source=(db,snapshot,roles))
                    state = operations.snapshot(self.root / (uid+".sqlite"), controls["from"], controls["through"])
                    linked = [a["detail"]["reportRows"] for a in state["acts"] if a["detail"].get("reportRows")]
                    self.assertEqual(len(linked),1)
                    self.assertEqual([r["rowId"] for r in linked[0]], [r["id"] for r in info["records"][:2]])
                    self.assertEqual(sorted(f["value"] for f in linked[0][0]["fields"].values()), ["0002","0003","West"])
                    self.assertEqual(set(linked[0][0]["fields"]),set(linked[0][1]["fields"]))

    def test_workbook_paging_and_header_only(self):
        workbook = Workbook()
        ws = workbook.active
        ws.title = "Extra"
        ws.append(["Company report"])
        ws.append(["Route","Label"])
        for i in range(55):
            ws.append([str(i).zfill(4),"value"])
        workbook.create_sheet("Empty").append(["Unseen","Heading"])
        stream = io.BytesIO()
        workbook.save(stream)
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w") as z:
            z.writestr("Regional.xlsx", stream.getvalue())
        for provider, data in [(qbo_files, fixture()), (xero_files, example())]:
            data["files"].append(upload("Regional.zip",package.getvalue()))
            key, review = provider.save(self.db,data)
            repo = import_review.provider(self.db,key)
            i = next(i for i,r in enumerate(review["reports"]) if r["file"].endswith("/ Extra"))
            self.assertEqual(inspect(self.db,key,repo,i,page=1)["matches"],56)
            self.assertEqual(inspect(self.db,key,repo,i,column=1,search="0042")["matches"],1)
            self.assertEqual(inspect(self.db,key,repo,i+1)["matches"],0)
            body = json.loads("".join(inspect(self.db,key,repo,i,export=True)))
            self.assertEqual(len(body["records"]),57)
            self.assertEqual(body["records"][0]["values"][0],"Company report")

    def test_open_report_and_xero_master_fields(self):
        data = fixture()
        data["files"].append(upload("Unpaid Bills.csv", b"Vendor,Bill no,Open Balance,Route\nCedar Office,B-138,950,001\n"))
        key, review = qbo_files.save(self.db,data)
        self.assertNotIn("blocked",review)
        bill = qbo_migration.load(self.db,key)[2]["Bill"]["T103"]
        self.assertEqual(bill["CustomField"][0]["StringValue"],"001")
        data = example()
        data["files"].append(upload("Contacts.csv", b"ContactName,EmailAddress,Route\nMaple,a@example.com,0004\n"))
        for f in data["files"]:
            raw = base64.b64decode(f["data"])
            if f["name"]=="Journal.csv":
                raw=raw.replace(b"Debit,Credit",b"Debit,Credit,Shift").replace(b"100,200,",b"100,200,,AM")
            if f["name"]=="Chart of Accounts.csv":
                raw=raw.replace(b"Code,Name,Type",b"Code,Name,Type,Region").replace(b"Checking,Bank",b"Checking,Bank,West")
            f.update(upload(f["name"],raw))
        key, review = xero_files.save(self.db,data)
        self.assertNotIn("blocked", review)
        records = xero_migration.translate(self.db,key)[2]
        self.assertEqual(next(iter(records["Customer"].values()))["CustomField"][0]["StringValue"],"0004")
        self.assertTrue(any(r.get("CustomField") for r in records["Account"].values()))
        self.assertTrue(any(r.get("JournalFieldLines") for r in records["JournalEntry"].values()))

    def test_quickbooks_products_and_distinct_journal_values(self):
        from openpyxl import load_workbook
        data = fixture()
        zipped = data["files"][0]
        package = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(zipped["data"]))) as src, zipfile.ZipFile(package, "w") as dest:
            for name in src.namelist():
                raw = src.read(name)
                if name.endswith("Journal.xlsx"):
                    workbook = load_workbook(io.BytesIO(raw))
                    sheet = workbook.active
                    sheet.cell(3, 10, "Territory")
                    for i, row in enumerate(sheet.iter_rows(),1):
                        if row[0].value == "T102":
                            sheet.cell(i,10, "East" if row[7].value else "West")
                    output = io.BytesIO()
                    workbook.save(output)
                    raw = output.getvalue()
                if name == "Products and services.csv":
                    raw = raw.replace(b"Sales Price",b"Sales Price,Route").replace(b"25\n",b"25,0007\n")
                dest.writestr(name,raw)
        zipped.update(upload(zipped["name"],package.getvalue()))
        key, review = qbo_files.save(self.db,data)
        self.assertNotIn("blocked",review)
        source = qbo_migration.load(self.db,key)[2]
        target = source["Invoice"]["T102"]
        self.assertEqual([f["CustomField"][0]["StringValue"] for f in target["JournalFieldLines"]],["East","West"])
        self.assertNotIn("CustomField",target)
        import_review.verify_workspace(self.db,key,self.root)
        snapshot = self.db.execute("SELECT id FROM sources").fetchone()[0]
        controls, _ = archive.read(self.db,snapshot)
        uid=operations.initialize(self.root,"Products",preview=True,source=(self.db,snapshot,controls["qbo"]["roles"]))
        state=operations.snapshot(self.root/(uid+".sqlite"), controls["from"], controls["through"])
        self.assertEqual(next(iter(state["products"][0]["custom"].values()))["value"],"0007")
        self.assertIn(["East","West"], [[f["value"] for f in act["detail"].get("journalFields",[])] for act in state["acts"]])
