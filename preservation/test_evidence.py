"""Adversarial manual exports and independent working-book damage checks."""
import io
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook

import qbo_files
import xero_files
from qbo_files.test_files import upload
from tests.generated_companies import exercise, generate
from .test_import_audit import opened, open_report, roundtrip, statement
from .test_connected_evidence import line, catalog
from .test_migration_checks import example, fixture, change, split, add
from .test_manual_integrity import books


class Evidence(TestCase):
    def test_reopened_summary_excludes_stock_costs_and_discounts(self):
        from .directory import verify_evidence

        for proof in ({"inventory": {"sales": {"S1": {"amount": "50.00", "cost": "12.00"}}}},
                      {"discountSales": {"S1": {"amount": "50.00", "cost": "0.00"}}}):
            controls = {"qbo": {"roles": {}, **proof}, "movement": {},
                        "documents": {"S1": {"amount": "50.00"}}}
            item = {"description": "Document amount", "amount": "50.00"}
            act = {"id": 1, "num": "S1", "contact": None, "ref": "101",
                   "detail": {"sourceId": "S1", "items": [item]}}
            state = {"acts": [act], "contacts": [], "accounts": [], "statements": [],
                     "reports": {"cash": {"closing": 0}}}
            rows = [(1, "S1", "2026-03-01", "Invoice", "101", "", "", "Revenue", 0, 6200)]
            verify_evidence(state, controls, {}, rows)
            item["amount"] = "62.00"
            with self.assertRaisesRegex(ValueError, "Reopened document items differ"):
                verify_evidence(state, controls, {}, rows)

    def test_intuit_directory_gutter_and_terminal_timestamp(self):
        from qbo_files.reader import classify
        from .evidence import bind

        stamp = "Friday, Dec 18, 2026 11:08:34 AM GMT-8"
        for kind in ("Customer", "Vendor"):
            title = kind + " Contact List"
            rows = [["", kind, "Email"], ["", "North", "a@example.org"]]
            def read(tail):
                origin = {"layout": True}
                table = rows + tail
                actual, records = classify(title, table, origin=origin, audit=2)
                self.assertEqual(actual, kind)
                bind({}, {"evidenceVersion": 2, "realm": "123"}, title, table, origin, actual, records)
                return records

            self.assertEqual(len(read([[stamp, "", ""], ["", "", ""]])), 1)
            self.assertEqual(len(read([["", stamp, ""]])), 2)
            for tail in ([[stamp, "North", ""]], [["Unlabeled", "", ""]],
                         [[stamp, "", ""], ["", "Another", ""]]):
                with self.assertRaisesRegex(ValueError, "without a column header"):
                    read(tail)
        rows = [["Account Name", "Type"], ["Checking", "Bank"],
                ["Friday, December 18, 2026 07:09 PM GMTZ", ""]]
        self.assertEqual(len(classify("Account List", rows, origin={"layout": True}, audit=2)[1]), 1)

    def test_intuit_month_range_and_nested_statement(self):
        from .periods import compare, period

        self.assertEqual(period("January - December 2026", False, "MDY"), ("2026-01-01", "2026-12-31"))
        self.assertEqual(period("Jan – Feb 2024", False, "MDY"), ("2024-01-01", "2024-02-29"))
        self.assertIsNone(period("Dec - Jan 2026", False, "MDY"))
        self.assertIsNone(period("January - December 2026", True, "MDY"))
        rows = [["January - December 2026", ""], ["", "Total"], ["Income", ""],
                ["   Services", ""], ["      Labor", ""], ["         Repair", "50"],
                ["Expenses", ""], ["   Repair", "185"], ["Net Income", "-135"]]
        groups = {"_statements": [("Profit and Loss", "Profit and loss", rows)]}
        roles = {"Services:Labor:Repair": "OPERATING_REVENUE", "Repair": "OPERATING_EXPENSE"}
        postings = [("2026-01-01", "Services:Labor:Repair", -5000), ("2026-12-31", "Repair", 18500)]
        def check():
            return compare(groups, {"realm": "123", "evidenceVersion": 2}, roles, postings)
        self.assertEqual(check()[0]["checked"], 3)
        rows[5][1] = "185"
        with self.assertRaisesRegex(ValueError, "Services:Labor:Repair"):
            check()

    def test_cash_labels_in_context(self):
        from .evidence import accrual

        for cells in (["Cash Basis Consulting", "2026"], ["2026-01-01", "ABC", "25", "Cash Basis"],
                      ["Notes about cash basis accounting"], ["Accrual Basis 2026-03-01"]):
            accrual([cells], "Journal", {"connectionVersion": 7})
        for cells in (["2026-03-01", "Cash Basis"], ["Reporting Basis: Cash", "2026-01-02"],
                      ["Cash Basis", "Wednesday, May 20, 2026", "10:30 AM"]):
            accrual([cells], "Journal", {"connectionVersion": 6})
            with self.assertRaisesRegex(ValueError, "accrual basis"):
                accrual([cells], "Journal", {"connectionVersion": 7})

    def test_printed_page_numbers_do_not_hide_the_report_basis(self):
        from .evidence import accrual
        for cells in (["Page 1", "Cash Basis Consulting"], ["2026-01-01", "ABC", "25", "Cash Basis"],
                      ["Notes about cash basis", "Page 2"], ["Page 1 of 2", "Accrual Basis"]):
            accrual([cells], "Journal", {"connectionVersion": 12})
        for make, month, account, cost in ((example, "Jan 2026", "Fees", 55),
                                            (fixture, "Dec 2026", "Rent", 1400)):
            for footer in ("Cash Basis | Page 1 of 2", "Page 1/2,Cash Basis", "Cash Basis,Page 1",
                           "12/31/2026,Cash Basis,Page 1 of 2", "Page 1 of 2,Cash Basis,12/31/2026",
                           "Printed 12/31/2026 | Reporting basis: Cash | Page 2 of 3",
                           "Page 1 of 2 – Cash Basis – 12/31/2026 11:30 AM"):
                with self.subTest(month=month, footer=footer):
                    p = make()
                    add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\n{footer}\n")
                    with self.assertRaisesRegex(ValueError, "accrual basis"):
                        opened(p)
            p = make()
            add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\nAccrual Basis | Page 1 of 2\n")
            self.assertTrue(opened(p)["acts"])
            p = make()
            add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\nCash Basis | Page 1 of 2\n")
            with patch("preservation.integrity.CONNECTION_VERSION", 11):
                self.assertTrue(opened(p)["acts"])

    def test_report_basis_and_print_details_in_any_order(self):
        from itertools import permutations
        from .evidence import accrual

        for parts in permutations(("Cash Basis", "Page 1 of 2", "Printed December 31, 2026")):
            for cells in (parts, [" | ".join(parts)]):
                with self.subTest(cells=cells), self.assertRaisesRegex(ValueError, "accrual basis"):
                    accrual([cells], "Journal", {"connectionVersion": 13})
        for cells in (["Page 1", "Cash Basis Consulting"], ["2026-01-01", "ABC", "25", "Cash Basis"],
                      ["Printed materials", "Page 2", "Cash Basis"], ["Accrual Basis", "Page 1"]):
            accrual([cells], "Journal", {"connectionVersion": 13})

        for make, month, account, cost in ((example, "Jan 2026", "Fees", 55),
                                           (fixture, "Dec 2026", "Rent", 1400)):
            for footer in ("Cash Basis | Page 1 of 2 | Printed 12/31/2026",
                           "12/31/2026,Page 1/2,Reporting Basis: Cash",
                           "Page 1 of 2,Cash Basis,31 December 2026",
                           "Cash Basis,Page 1,Printed on 12/31/2026"):
                p = make()
                add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\n{footer}\n")
                with self.subTest(month=month, footer=footer), self.assertRaisesRegex(ValueError, "accrual basis"):
                    opened(p)
            p = make()
            add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\nCash Basis | Page 1 of 2 | Printed 12/31/2026\n")
            with patch("preservation.integrity.CONNECTION_VERSION", 12):
                self.assertTrue(opened(p)["acts"])

    def test_print_metadata_cannot_mask_cash_basis(self):
        from .evidence import accrual
        from .reference_fields import CONNECTION_VERSION
        for cells in (["Cash Basis", "Page 2", "Printed: 12/31/2026"],
                      ["Run date: 31 Dec 2026", "Reporting Basis: Cash", "Run time: 09:15"],
                      ["Cash Basis | Page 2 | Run date 12/31/2026"],
                      ["Report generated on Thursday, December 31, 2026", "Cash Basis", "09:15 PM GMT"],
                      ["Cash Basis", "Page 2", "Thursday December 31 2026"]):
            with self.subTest(cells=cells), self.assertRaisesRegex(ValueError, "accrual basis"):
                accrual([cells], "Statement", {"connectionVersion": CONNECTION_VERSION})
        for cells in (["Cash Basis Consulting", "Run date: 12/31/2026"],
                      ["2026-01-01", "ABC", "25", "Cash Basis"],
                      ["Run date changed", "Cash Basis"], ["Cash Basis", "Page 2", "Printed materials"]):
            accrual([cells], "Journal", {"connectionVersion": CONNECTION_VERSION})

        for make, month, account, cost in ((example, "Jan 2026", "Fees", 55),
                                           (fixture, "Dec 2026", "Rent", 1400)):
            for basis in ("Cash", "Accrual"):
                p = make()
                add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\n"
                    f"{basis} Basis | Page 2 | Run date 12/31/2026\n")
                with self.subTest(month=month, basis=basis):
                    if basis == "Cash":
                        with self.assertRaisesRegex(ValueError, "accrual basis"):
                            opened(p)
                        with patch("preservation.integrity.CONNECTION_VERSION", 13):
                            self.assertTrue(opened(p)["acts"])
                    else:
                        self.assertTrue(opened(p)["acts"])

    def test_zoned_print_details_do_not_hide_basis_or_change_old_imports(self):
        from .evidence import accrual
        from .reference_fields import CONNECTION_VERSION

        for cells in (["Run date: 12/31/2026", "Cash Basis", "Run time: 09:15 GMT+05:00"],
                      ["Generated 2026-12-31T23:59:59.123-03:30", "Accounting basis: cash"],
                      ["Run time: 09:15:10 UTC-0430", "Cash Basis", "Page 1"],
                      ["Report generated on 2026-12-31T14:30:00Z", "Cash Basis", "Page 1 of 1"]):
            with self.subTest(cells=cells), self.assertRaisesRegex(ValueError, "accrual basis"):
                accrual([cells], "Statement", {"connectionVersion": CONNECTION_VERSION})
        for cells in (["2026-01-01T09:35Z", "Cash Basis Consulting"],
                      ["Report generated on 2026-12-31T14:30:00Z", "Cash Basis", "invoice 100"],
                      ["2026-12-31", "Cash Basis", "9.15"]):
            accrual([cells], "Journal", {"connectionVersion": CONNECTION_VERSION})

        for make, month, account, cost in ((example, "Jan 2026", "Fees", 55),
                                           (fixture, "Dec 2026", "Rent", 1400)):
            for stamp in ("Run date: 12/31/2026 | {} Basis | Run time: 09:15 GMT+05:00",
                          "Report generated on 2026-12-31T14:30:00Z | {} Basis | Page 1 of 1"):
                for basis in ("Cash", "Accrual"):
                    p = make()
                    add(p, "Profit and Loss.csv", f"Account,{month}\n{account},{cost}\n{stamp.format(basis)}\n")
                    with self.subTest(account=account, stamp=stamp, basis=basis):
                        if basis == "Cash":
                            with self.assertRaisesRegex(ValueError, "accrual basis"):
                                opened(p)
                            with patch("preservation.integrity.CONNECTION_VERSION", 14):
                                self.assertTrue(opened(p)["acts"])
                        else:
                            self.assertTrue(opened(p)["acts"])

    def test_statement_metadata_and_footer(self):
        from .test_migration_checks import add
        for make, month, account, cost in ((example, "Jan 2026", "Fees", 55),
                                             (fixture, "Dec 2026", "Rent", 1400)):
            for extra, value, footer, reason in (
                ("", "", "Cash Basis 12/31/2026 5:30 PM", "accrual basis"),
                ("", "", "Monday December 21 2026 02:25 PM GMT  Cash Basis", "accrual basis"),
                ("", "", "Accounting Method,Cash", "accrual basis"),
                (",Currency,Currency", ",EUR,USD", "", "conflicting currency"),
                (",Company ID,CompanyID", ",wrong,{id}", "", "conflicting companyid"),
                (",Accounting Basis", ",Cash", "", "accrual basis"),
                ("", ",999", "", "past the header"),
            ):
                with self.subTest(provider=make.__name__, reason=reason):
                    p = make()
                    row = f"{account},{cost}" + value.format(id=p["companyId"])
                    add(p, "Profit and Loss.csv", f"Account,{month}{extra}\n{row}\n{footer}\n")
                    with self.assertRaisesRegex(ValueError, reason):
                        opened(p)
            p = make()
            p["companyId"] = "2026"
            add(p, "Profit and Loss.csv", f"Company ID,2026\nAccount,{month},Currency,Currency\n{account},{cost},USD,USD\nAccrual Basis 12/31/2026\n")
            self.assertTrue(opened(p)["acts"])

    def test_statement_amounts_need_both_labels(self):
        for make, month, account, amount in ((example, "Jan 2026", "Fees", 55),
                                              (fixture, "Dec 2026", "Rent", 1400)):
            for label, value, extra, error in (
                ("", "", ",123456\n", "row 3.*account"),
                (",", ",123456", "", "column 3.*heading"),
                (",Feb 26", ",123456", "", "invalid date column"),
            ):
                with self.subTest(provider=make.__name__, error=error):
                    p = make()
                    body = f"Account,{month}{label}\n{account},{amount}{value}\n{extra}"
                    add(p, "Profit and Loss.csv", body)
                    with self.assertRaisesRegex(ValueError, error):
                        opened(p)
            p = make()
            add(p, "Profit and Loss.csv", f",{month},,Note\n{account},{amount},,reference\n,,,\n")
            self.assertTrue(opened(p)["acts"])

    def test_nested_balance_sheet_amounts_need_both_labels(self):
        from tests.generated_companies import money
        from tests.mutations import bundle, statement_layout

        for provider in (qbo_files, xero_files):
            for seed, (defect, reason) in enumerate((("row", "without an account"),
                                                     ("heading", "no heading"),
                                                     ("period", "invalid date column")), 16324):
                with self.subTest(provider=provider.__name__, defect=defect):
                    p, totals, _ = generate(provider, seed, "clean_shuffled")
                    statement_layout(p, money(totals["Checking"]), defect=defect)
                    bundle(p, seed)
                    with self.assertRaisesRegex(ValueError, reason):
                        roundtrip(provider, p)

    def test_previous_statement_layout_replays(self):
        from .periods import compare

        rows = [["Account", "Jan 2026", ""], ["Fees", "55", "111"], ["", "9"]]
        groups = {"_statements": [("Report.csv", "Profit and loss", rows)]}
        result = compare(groups, {"connectionVersion": 7, "evidenceVersion": 2},
                         {"Fees": "OPERATING_EXPENSE"}, [("2026-01-02", "Fees", 5500)])
        self.assertEqual(result[0]["checked"], 1)

    def test_statement_honors_inferred_xero_cutoff(self):
        import base64
        from .test_migration_checks import add
        for month in ("Jan", "Feb"):
            p = example()
            p.pop("through", None)
            trial = next(f for f in p["files"] if f["name"] == "Trial Balance.csv")
            trial.update(upload(trial["name"], b"As of January 31, 2026\n" + base64.b64decode(trial["data"])))
            add(p, "Profit and Loss.csv", f"Account,{month} 2026\nFees,{55 if month == 'Jan' else 0}\n")
            if month == "Jan":
                self.assertTrue(opened(p)["acts"])
            else:
                with self.assertRaisesRegex(ValueError, "outside the selected"):
                    opened(p)

    def test_damaged_csv_never_becomes_single_column_or_corrupt_text(self):
        for provider in (qbo_files, xero_files):
            for fault in ("csv_quotes", "csv_encoding"):
                with self.subTest(provider=provider.__name__, fault=fault):
                    self.assertEqual(exercise(provider, 23, fault), "rejected")

    def test_csv_preserves_quoted_lines_encodings_and_originals(self):
        from .reader import tables
        for ending in ("\r", "\n", "\r\n"):
            for sep in (",", ";", "\t"):
                with self.subTest(ending=ending, sep=sep):
                    text = f'Name{sep}Note{ending}{ending}André{sep}" 001{ending}a,;""b "'
                    expected = [["Name", "Note"], [], ["André", f' 001{ending}a,;"b ']]
                    for encoding in ("utf-8-sig", "cp1252"):
                        data = [("Notes.csv", text.encode(encoding))]
                        self.assertEqual(list(tables(data, preserve_text=True, strict=2, csv_checks=True)),
                                         [("Notes.csv", expected)])
        for make in (fixture, example):
            p = make()
            p["files"].append(upload("Customer notes.csv", text.encode("cp1252")))
            self.assertTrue(opened(p)["acts"])

    def test_zipped_csv_replacement_can_be_retried_without_changing_original(self):
        from contextlib import closing
        from hashlib import sha256
        from zipfile import ZipFile
        import archive

        def report(data):
            buf = io.BytesIO()
            with ZipFile(buf, "w") as z:
                z.writestr("Extras/Customer notes.csv", data)
            return buf.getvalue()

        for make, provider, download in ((fixture, qbo_files, qbo_files.original),
                                         (example, xero_files, xero_files.download)):
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                payload = make()
                original = report(b'Name,Note\nAlex,"001"')
                payload["files"].append(upload("Notes.zip", original))
                key, review = provider.save(db, payload)
                self.assertFalse(review.get("blocked"))
                digest = sha256(original).hexdigest()
                replacement = dict(payload, capture=key, replaceOriginal=digest)
                for data, why in ((b'Name,Note\nAlex,"missing', "CSV quotes"),
                                  (b"\xef\xbb\xbfName,Note\nAlex,\xff", "UTF-8")):
                    with self.assertRaisesRegex(ValueError, "Customer notes.csv.*" + why):
                        provider.save(db, dict(replacement, files=[upload("Notes.zip", report(data))]))
                    self.assertEqual(download(db, key, digest)[0], original)
                fixed = report(b'Name,Note\nAlex,"001, extra"')
                new_key, review = provider.save(db, dict(replacement, files=[upload("Notes.zip", fixed)]))
                self.assertFalse(review.get("blocked"))
                self.assertNotEqual(new_key, key)
                self.assertEqual(download(db, new_key, sha256(fixed).hexdigest())[0], fixed)
                self.assertEqual(download(db, key, digest)[0], original)

    def test_nested_limits_and_legacy_replay(self):
        from zipfile import ZipFile
        from .reader import tables, MAX_ZIP_DEPTH

        def wrap(name, content):
            buf = io.BytesIO()
            with ZipFile(buf, "w") as z:
                z.writestr(name, content)
            return buf.getvalue()

        meta = {"connectionVersion": 7, "csvChecks": True}
        raw = b"Code,Value\nA,0007\n"
        inner = wrap("sub/Report.csv", raw)
        outer = wrap("inner.zip", inner)
        source = [("Reports.zip", outer)]
        self.assertEqual(list(tables(source, meta={"connectionVersion": 6})), [("inner.zip", [])])
        self.assertEqual(list(tables(source, meta=meta))[0][1][-1], ["A", "0007"])
        with patch("preservation.reader.MAX_EXPANDED", len(inner)+len(raw)-1):
            with self.assertRaisesRegex(ValueError, "Oversized"):
                list(tables(source, meta=meta))
        with patch("preservation.reader.MAX_CELLS", 4):
            with self.assertRaisesRegex(ValueError, "Too much spreadsheet"):
                list(tables(source * 2, meta=meta))
        with self.assertRaisesRegex(ValueError, "invalid ZIP"):
            list(tables([("Bad.zip", wrap("inner.zip", wrap("../bad.csv", raw)))], meta=meta))
        for _ in range(MAX_ZIP_DEPTH - 1):
            inner = wrap("inner.zip", inner)
        self.assertTrue(list(tables([("limit.zip", inner)], meta=meta)))
        with self.assertRaisesRegex(ValueError, "Too many nested"):
            list(tables([("outer.zip", wrap("inner.zip", inner))], meta=meta))

    def test_csv_legacy_replay_and_new_validation(self):
        from .reader import tables
        for data, legacy in ((b'Name,Note\nAlex,"missing', [["Name,Note"], ['Alex,"missing']]),
                             (b"\xef\xbb\xbfName,Note\nAlex,\xff", [["ï»¿Name","Note"], ["Alex","ÿ"]])):
            files = [("Notes.csv", data)]
            self.assertEqual(list(tables(files, strict=2)), [("Notes.csv", legacy)])
            with self.assertRaisesRegex(ValueError, "Notes.csv"):
                list(tables(files, strict=2, csv_checks=True))
        with self.assertRaisesRegex(ValueError, "CSV quotes"):
            list(tables([("Notes.csv", b"Name,Note\n"*70 + b'Alex,"missing')], strict=2, csv_checks=True))

    def test_empty_rows_share_the_batch_limit(self):
        from .reader import tables
        with patch("preservation.reader.MAX_CELLS", 10):
            for strict in (False, 2):
                with self.assertRaisesRegex(ValueError, "Too much spreadsheet data"):
                    list(tables([("first.csv", b"1,2\n"), ("second.csv", b"\n"*9)], strict=strict,
                                csv_checks=True))

    def test_explicit_metadata_and_empty_reports(self):
        import base64
        for make in (example, fixture):
            with self.subTest(provider=make.__name__):
                p = make()
                trial = next(f for f in p["files"] if f["name"] == "Trial Balance.csv")
                raw = base64.b64decode(trial["data"])
                labels = f'Company ID,{p["companyId"]}\nCurrency: USD\nAccounting Method: Accrual\n'
                trial.update(upload(trial["name"], labels.encode()+raw))
                p["files"].append(upload("Invoices.pdf", b"%PDF-1.7"))
                self.assertTrue(opened(p)["acts"])
                for label, reason in (("Company ID,WRONG", "different company ID"),
                                      ("Currency,EUR", "another currency"),
                                      ("Report basis: Cash", "accrual basis")):
                    trial.update(upload(trial["name"], (label+"\n").encode()+raw))
                    with self.assertRaisesRegex(ValueError, reason):
                        opened(p)
                p = make()
                stream = io.BytesIO()
                wb = Workbook()
                wb.active.title = "Trial Balance"
                wb.save(stream)
                p["files"].append(upload("Empty.xlsx", stream.getvalue()))
                with self.assertRaisesRegex(ValueError, "recognized header"):
                    opened(p)

    def test_empty_optional_directory(self):
        for make, title, header in ((example, "Contacts", "ContactName,EmailAddress"),
                                    (fixture, "Vendors", "Vendor,Email")):
            with self.subTest(directory=title):
                p = make()
                add(p, title + ".csv", header + "\n")
                self.assertTrue(opened(p)["acts"])
                change(p, -1, header, header + "\n,missing-name@example.org")
                with self.assertRaises(ValueError):
                    opened(p)

    def test_combined_regressions(self):
        for provider in (qbo_files,xero_files):
            for seed in (0,1,6,7,42,100,223):
                with self.subTest(seed=seed,provider=provider.__name__):
                    self.assertEqual(exercise(provider,seed,"mixed_evidence"), "rejected")

    def test_recognized_financial_conflicts(self):
        for make in (example, fixture):
            for key,value in (("TotalTax","9999"),("Subtotal","888"),("Quantity","bad"),
                              ("DiscountRate","150"),("DiscountAmount","-25"),("Payment Status","Paid")):
                with self.subTest(field=key,provider=make.__name__):
                    if make == example:
                        p = line(example(), key, value)
                    else:
                        p = open_report()
                        change(p,-1,"Due Date","Due Date,"+key)
                        change(p,-1,"3000,2026-12-25","3000,2026-12-25,"+value)
                    with self.assertRaisesRegex(ValueError,"tax|subtotal|quantity|discount|paid"):
                        opened(p)
        for names,values in (("LineAmount,TaxAmount","105,20"), ("TotalTax,Subtotal","20,105")):
            with self.assertRaisesRegex(ValueError,"tax posted"):
                opened(line(example(),names,values))

    def test_duplicate_and_inconsistent_contacts(self):
        for make, title, name in ((example,"Contacts","ContactName"), (fixture,"Vendors","Vendor")):
            p=make()
            add(p,title+".csv",name+",Email,Email\nLido,a@example.com,b@example.com\n")
            with self.assertRaisesRegex(ValueError,"columns"):
                opened(p)
            for field in ("Tenant Name","Organisation Name"):
                p=make()
                add(p,title+".csv",name+",Email,"+field+"\nLido,a@example.com,Another company\n")
                with self.assertRaisesRegex(ValueError,"different company"):
                    opened(p)

    def test_preserve_padded_digits_and_quoted_cells(self):
        for make, title, name in ((example,"Contacts","ContactName"), (fixture,"Vendors","Vendor")):
            p=make()
            add(p,title+".csv",name+',Email,Notes\nLido,x@example.org,"Discuss cash basis;a;b;c;d;e;f;g;h"\n')
            self.assertIn("Lido",[c["name"] for c in opened(p)["contacts"]])
            p=make()
            book=Workbook()
            sheet=book.active
            sheet.title=title
            sheet.append([name,"Email","Phone","Custom Field: Zone"])
            sheet.append(["Lido","x@example.org",1234,42])
            sheet["C2"].number_format=sheet["D2"].number_format="00000"
            buf=io.BytesIO()
            book.save(buf)
            p["files"].append(upload(title+".xlsx",buf.getvalue()))
            record=next(c for c in opened(p)["contacts"] if c["name"]=="Lido")
            self.assertEqual(record["phone"], "01234")
            self.assertEqual(next(iter(record["custom"].values()))["value"], "00042")

    def test_inactive_history(self):
        for make,title,name in ((example,"Contacts","ContactName"), (fixture,"Vendors","Vendor")):
            p=catalog(make())
            change(p,-1,"SKU" if make==fixture else "SalesTaxRate",
                   "SKU,Active" if make==fixture else "SalesTaxRate,Status")
            change(p,-1,"00097\n" if make==fixture else ",Sales Tax\n",
                   "00097,No\n" if make==fixture else ",Sales Tax,ARCHIVED\n")
            add(p,title+".csv",name+",Email,ContactStatus\nLido,x@example.org,ARCHIVED\n")
            s=opened(p)
            self.assertNotIn("00097",[v.get("sku") for v in s["products"]])
            self.assertIn("Lido (inactive)",[c["name"] for c in s["contacts"]])
            self.assertGreaterEqual(sum(not r["active"] for r in s["sourceDirectory"]),2)

    def test_tracking_identity(self):
        h="TrackingName1,TrackingOption1,TrackingCategoryID1,TrackingOptionID1"
        p=line(example(),h,"Region,East,CAT1,OPT1")
        d=next(a["detail"] for a in opened(p)["acts"] if a["kind"]=="Invoice")
        self.assertEqual(next(iter(d["custom"].values()))["trackingOptionId"],"OPT1")
        line(p,h,"Region,West,CAT1,OPT1",index=4)
        with self.assertRaisesRegex(ValueError,"tracking IDs"):
            opened(p)

    def test_independent_bank_flags(self):
        def sample(make, cleared, reconciled, report, column="Reconciled"):
            p = statement(make, 75 if make == books else 200)
            if make == books:
                change(p, 1, "Num,Clr", "Num,Clr,Reconciled")
                change(p, 1, "Checking,25,,Bravo,2,", f"Checking,25,,Bravo,2,{cleared},{reconciled}")
            else:
                change(p, 1, "Debit,Credit", "Debit,Credit,Cleared,Reconciled")
                change(p, 1, "INV1,100,25,", f"INV1,100,25,,{cleared},{reconciled}")
            change(p, -1, "Cleared,", f"Cleared,{column},")
            change(p, -1, ",Yes,", ",Yes,Yes,")
            change(p, -1, ",No,", f",{report},")
            return p

        for make in (books, example):
            for cleared, reconciled, report in (("Yes", "No", "No,No"), ("No", "No", "Yes,No"),
                                                ("No", "", "Yes,No"), ("Yes", "Yes", "Yes,No")):
                with self.subTest(make=make.__name__, cleared=cleared, reconciled=reconciled, report=report):
                    with self.assertRaisesRegex(ValueError, "contradicts|Conflicting bank"):
                        opened(sample(make, cleared, reconciled, report))
            for cleared, reconciled, report, column in (("Yes", "", "Yes,No", "Reconciled"),
                                                         ("Yes", "No", ",No", "Reconciled"),
                                                         ("", "No", "Yes,No", "Is Reconciled"),
                                                         ("Yes", "No", "Yes,Unreconciled", "Status")):
                with self.subTest(make=make.__name__, report=report, column=column):
                    state = opened(sample(make, cleared, reconciled, report, column))
                    self.assertEqual(sum(bool(a.get("marked")) and not a["cleared"] for a in state["acts"]), 1)
                    self.assertEqual(sum(bool(a["cleared"]) for a in state["acts"]), 1)

    def test_bank_flag_aliases_and_legacy_replay(self):
        p = statement(books, 75)
        for i, mark in ((1, "Yes"), (2, "No")):
            change(p, i, "Num,Clr", "Num,Clr,Is Reconciled")
            change(p, i, "Checking,25,,Bravo,2,", f"Checking,25,,Bravo,2,{mark},No")
        with self.assertRaisesRegex(ValueError, "Conflicting bank flags"):
            opened(p)

        for provider in (qbo_files, xero_files):
            with self.subTest(provider=provider.__name__):
                payload = generate(provider, 255781, "bank_clear_conflict")[0]
                save = provider.save

                def historical_save(*args, **kwargs):
                    with patch("preservation.integrity.CONNECTION_VERSION", 8):
                        return save(*args, **kwargs)

                # Only the initial capture uses the old writer. Verification,
                # portable restore and reopening must follow its stored version.
                with patch.object(provider, "save", historical_save):
                    previous = roundtrip(provider, payload)
                self.assertTrue(any(a.get("marked") for a in previous["acts"]))
                with self.assertRaisesRegex(ValueError, "Bank history contradicts"):
                    roundtrip(provider, payload)

    def test_statement_evidence(self):
        for make,closing in ((books,75),(example,200)):
            p=statement(make,closing)
            change(p,-1,"Cleared,","Cleared,Reconciled,")
            change(p,-1,",Yes,",",Yes,Yes,")
            change(p,-1,",No,",",Yes,No,")
            s=opened(p)
            self.assertEqual(sum(bool(a.get("marked")) and not a["cleared"] for a in s["acts"]),1)
            change(p,-1,",Yes,Yes,",",No,Yes,")
            with self.assertRaisesRegex(ValueError,"uncleared"):
                opened(p)
            for label,amount in (("Deposit","999999"),("Withdrawal","999999"),("Currency Code","EUR")):
                t=statement(make,closing)
                change(t,-1,"Cleared,","Cleared,"+label+",")
                change(t,-1,",Yes,",",Yes,"+amount+",")
                with self.assertRaisesRegex(ValueError,"bank|currency"):
                    opened(t)

    def test_equal_invoice_wrong_id_and_date(self):
        p=split(True)
        change(p,3,"AmountDue","AmountDue,InvoiceID")
        change(p,3,"125,115","125,100,D1")
        change(p,3,",15,0",",125,125,D2")
        change(p,1,'INV2,110,15,','INV2,110,125,')
        change(p,1,'INV2,400,,15','INV2,400,,125')
        change(p,2,'110,115,','110,225,')
        change(p,2,'400,,140','400,,250')
        change(p,-1,"4,INV1,10\n4,INV2,15","4,INV1,25")
        change(p,1,"Debit,Credit","Debit,Credit,InvoiceID")
        change(p,1,"PMT-04,110,,25","INV2,110,,25,D2")
        with self.assertRaisesRegex(ValueError,"allocation targets"):
            opened(p)
        change(p,1,"INV2,110,,25,D2","INV1,110,,25,D1")
        opened(p)
        change(p,-1,"Amount Applied","Amount Applied,Payment Date")
        change(p,-1,"INV1,25","INV1,25,2020-01-01")
        with self.assertRaisesRegex(ValueError,"payment date"):
            opened(p)

    def test_period_totals(self):
        for make in (books,example):
            for name,body in (("Profit and Loss","Account,2026\nTotal Income,999999\n"),
                              ("Balance Sheet","Account,2026-12-31,Total\nChecking,"+
                              ("100" if make==books else "225")+",999999\n"),
                              ("Balance Sheet","Account,2026-12-31,Currency\nChecking,100,EUR\n")):
                p=make()
                add(p,name+".csv",body)
                with self.assertRaisesRegex(ValueError,"journal|currency"):
                    opened(p)

    def test_reopened_tampering(self):
        # One real restored capture per provider. Test each field independently
        # on a copy of that actual snapshot, preserving the originals.
        from . import directory
        real=directory.verify_reopened
        for provider in (qbo_files,xero_files):
            def inspect(s,c,originals,rows):
                real(s,c,originals,rows)
                for fault in ("party","ref","sourceRef","sourceId","line","cash","role","reverseLink",
                              "name","sourceLines","partyFields","active"):
                    with self.subTest(provider=provider.__name__,fault=fault):
                        state=deepcopy(s)
                        a=next(b for b in state["acts"] if b["kind"]=="Invoice")
                        d=a["detail"]
                        if fault in ("party","ref"): a[fault]="changed"
                        if fault in ("sourceRef","sourceId"): d[fault]="changed"
                        if fault=="line": d["items"][0]["amount"]="99999999"
                        if fault=="cash": state["reports"]["cash"]["closing"]+=1
                        if fault=="role": next(v for v in state["accounts"] if v["role"]=="BANK")["role"]="EXPENSE"
                        if fault=="reverseLink": a["links"][0]["amount"]+=1
                        if fault=="name": next(v for v in state["contacts"] if v["id"]==a["contact"])["name"]="changed"
                        if fault=="sourceLines": d["sourceLines"]=[{"bad":"1"}]
                        if fault=="partyFields": d["partyFields"]={}
                        if fault=="active": next(v for v in state["sourceDirectory"] if v["kind"]=="Customer")["active"]=0
                        with self.assertRaisesRegex(ValueError,"Reopened"):
                            real(state,c,originals,rows)
            with patch.object(directory,"verify_reopened",side_effect=inspect) as verify:
                roundtrip(provider,generate(provider,6,"clean_shuffled")[0])
                verify.assert_called()


class ReportMatrix(TestCase):
    """Exercise every generated schema, including new report columns as they appear."""

    def test_all_report_boundaries(self):
        import base64
        import csv
        from contextlib import closing
        import archive

        for provider in (qbo_files, xero_files):
            original = generate(provider, 6, "clean_shuffled")[0]
            for i, f in enumerate(original["files"]):
                rows = list(csv.reader(io.StringIO(base64.b64decode(f["data"]).decode())))
                header = rows[0]
                xero = provider is xero_files
                checks = [
                    ("Tenant ID" if xero else "Company ID", "999999"),
                    ("Organisation Name" if xero or f["name"] == "Customers.csv" else "Company Name", "Other company"),
                    ("Currency", "EUR"), ("Currency Code", "EUR"),
                    ("Exchange Rate", "2.5"),
                ]
                for label, value in checks + [(name,"CONFLICT") for name in header] + [
                    ("missing header",None), ("overflow",None), ("unlabelled",None),
                    ("interior gap", None),
                ]:
                    changed = deepcopy(rows)
                    if label == "missing header":
                        changed = changed[1:]
                    elif label == "interior gap":
                        changed[0].insert(1, "")
                        for r in changed[1:]:
                            r.insert(1, "999")
                    elif label == "overflow":
                        changed[1].append("999")
                    else:
                        changed[0].append("" if label=="unlabelled" else label)
                        for r in changed[1:]:
                            r.append(value or "999")
                    buf=io.StringIO()
                    csv.writer(buf).writerows(changed)
                    p=deepcopy(original)
                    p["files"][i]=upload(f["name"],buf.getvalue().encode())
                    with self.subTest(provider=provider.__name__,file=f["name"],column=label), \
                            closing(archive.connect(":memory:")) as db:
                        try:
                            _, review = provider.save(db,p)
                        except ValueError as exc:
                            self.assertTrue(str(exc))
                        else:
                            self.assertTrue(review.get("blocked"), "Damaged report accepted")
