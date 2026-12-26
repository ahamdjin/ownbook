"""Check source relationships and continued use after a portable restore."""
import base64
from contextlib import closing
from unittest import TestCase

import archive
import operations
from tests.generated_companies import generate, money, qbo_files, xero_files, roundtrip
from .test_financial_columns import column, table
from .test_migration_checks import add, split
from .mapping import revise

PROVIDERS = (qbo_files, xero_files)


class Connections(TestCase):
    def test_against_posted_records(self):
        for m in PROVIDERS:
            pay, sale = ("Payments", "Open Invoices") if m is qbo_files else ("Allocations", "Invoices")
            for file, label, value in [
                (pay, "Applied To Invoice", "INV-9999"), (pay, "Transaction Date", "2000-01-01"),
                (pay, "Customer Name", "Another client"), (pay, "Payment Reference", "WRONG"),
                (pay, "Sales Invoice ID", "WRONG"), (sale, "Sales Invoice ID", "WRONG"),
                (sale, "Invoice Num", "INV-9999"), (sale, "Bill Ref", "INV-0000"),
                (pay, "Vendor ID", "WRONG"), (sale, "Customer Name", "Another client"),
                (sale, "Vendor ID", "WRONG"), ("Bank", "Customer Name", "Another client"),
                ("Bank", "Payment Reference", "WRONG"), ("Bank", "Invoice Number", "INV-9999"),
                ("Bank", "Contact ID", "WRONG"),
            ]:
                with self.subTest(provider=m.__name__, report=file, field=label):
                    p = generate(m, 2, "clean_shuffled")[0]
                    column(p, file, label, value)
                    with self.assertRaisesRegex(ValueError, "conflict|different|wrong|repeated|match|party"):
                        roundtrip(m, p)

    def test_linked_rows_and_bank(self):
        for m in PROVIDERS:
            with self.subTest(provider=m.__name__):
                p = generate(m, 2, "clean_shuffled")[0]
                number = "R-0000" if m is qbo_files else "INV-0000"
                payment = "T2" if m is qbo_files else "p2"
                column(p, "Bank", "Payment Reference", number)
                column(p, "Bank", "Customer Name", "Total for Services")
                column(p, "Bank", "Applied To Invoice", "INV-0000")
                if m is qbo_files:
                    column(p, "Customers", "Contact ID", "00000000020")
                column(p, "Bank", "Contact ID", "00000000020")
                add(p, "One.csv", f"Payment ID,Customer,Dispatch\n{payment},Total for Services,  007  \n")
                add(p, "Two.csv", f"Payment ID,Customer,Dispatch\n{payment},Total for Services,007\n")
                add(p, "Three.csv", f"Payment Reference,Contact ID,Zone\n{number},00000000020,East\n")
                add(p, "Wrong.csv", f"Payment ID,Customer,Dispatch\n{payment},Wrong,009\n")
                add(p, "WrongRole.csv", "Invoice Number,Vendor,Dispatch\nINV-0000,Total for Services,010\n")
                with closing(archive.connect(":memory:")) as db:
                    _, review = m.save(db, p)
                    self.assertEqual(review["reconciliation"].get("Unmatched"), 2)
                acts = roundtrip(m, p)["acts"]
                receipt = next(a for a in acts if a["kind"] == "Receipt")
                values = [f["value"] for row in receipt["detail"]["reportRows"] for f in row["fields"].values()]
                self.assertCountEqual(values, ["  007  ", "007", "East"])

    def test_edit_does_not_lose_prior_fields_or_target(self):
        for m in PROVIDERS:
            with self.subTest(provider=m.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(m, 2, "clean_shuffled")[0]
                add(p, "Extras.csv", "Slot,Route\n001,West\n")
                key, review = m.save(db, p)
                i = next(i for i,r in enumerate(review["reports"]) if r["file"] == "Extras.csv")
                a, b = [f["id"] for f in review["reports"][i]["table"]["fields"]]
                target = next(k for k,v in review["targets"].items() if v.startswith("Invoice"))
                first,_ = revise(db, dict(revisionOf=key, report=i, row=1, target=target, values={a:"002"}))
                _,final = revise(db, dict(revisionOf=first, report=i, row=1, values={b:"South"}))
                self.assertEqual(final["outcomes"][str(i)]["1"]["target"], target)
                self.assertEqual(next(iter(final["changes"].values()))["values"], {a:"002", b:"South"})

    def test_alternate_target_heading(self):
        for m in PROVIDERS:
            with self.subTest(provider=m.__name__):
                p = generate(m, 2, "clean_shuffled")[0]
                def rename(rows):
                    rows[0][rows[0].index("Applied To")] = "Applied To Invoice" if m is qbo_files else "Invoice Number"
                table(p, "Payments" if m is qbo_files else "Allocations", rename)
                state = roundtrip(m, p)
                self.assertEqual(next(a for a in state["acts"] if a["kind"] == "Invoice")["balance"], 77836)

    def test_bank_and_supporting_journal_identifiers(self):
        for m, label, correct, wrong in ((qbo_files, "Trans ID", "T2", "T3"),
                                         (xero_files, "Journal Number", "#00002", "3"),
                                         (xero_files, "Journal ID", "00002", "4")):
            with self.subTest(provider=m.__name__, column=label):
                p = generate(m, 4, "clean_shuffled")[0]
                column(p, "Bank", label, wrong)
                with self.assertRaisesRegex(ValueError, "matching bank transaction"):
                    roundtrip(m, p)
                p = generate(m, 4, "clean_shuffled")[0]
                column(p, "Bank", label, correct)
                add(p, "Route.csv", f"{label},Route\n{correct},South\n")
                state = roundtrip(m, p)
                receipt = next(a for a in state["acts"] if a["kind"] == "Receipt")
                fields = receipt["detail"]["reportRows"][0]["fields"]
                self.assertEqual([f["value"] for f in fields.values()], ["South"])

    def test_journal_payment_identity(self):
        p = generate(xero_files, 2, "clean_shuffled")[0]
        def identify(rows):
            rows[0].append("Payment ID")
            for row in rows[1:]:
                row.append("00012" if row[0] == "2" else "")
        table(p, "Journal", identify)
        state = roundtrip(xero_files, p)
        pay = next(a for a in state["acts"] if a["kind"] == "Receipt")
        self.assertEqual(pay["detail"]["sourcePaymentId"], "00012")
        column(p, "Allocations", "Payment ID", "00013")
        with self.assertRaisesRegex(ValueError, "conflicting payment IDs"):
            roundtrip(xero_files, p)

    def test_split_and_original_payment_id(self):
        p = split(True)
        column(p, "Allocations", "Payment ID", "00013")
        column(p, "Allocations", "Payment Reference", "PMT-04")
        add(p, "Delivery.csv", "Payment ID,Invoice Number,Contact,Dispatch\n"
            "00013,INV1,Maple, A \n00013,INV2,Maple, B \n00013,INV3,Maple,X\n")
        state = roundtrip(xero_files, p)
        pay = next(a for a in state["acts"] if a["kind"] == "Receipt")
        self.assertEqual(pay["detail"]["sourcePaymentId"], "00013")
        self.assertCountEqual([link["amount"] for link in pay["links"]], [1000, 1500])
        fields = [f["value"] for row in pay["detail"]["reportRows"] for f in row["fields"].values()]
        self.assertCountEqual(fields, [" A ", " B "])

    def test_reopened_evidence(self):
        from copy import deepcopy
        from unittest.mock import patch
        from . import directory
        real = directory.verify_reopened
        def inspect(state, controls, originals, rows):
            real(state, controls, originals, rows)
            for fault in ("detached", "moved", "changed", "print"):
                changed = deepcopy(state)
                detail = next(a["detail"] for a in changed["acts"] if a["kind"] == "Invoice")
                linked = detail["reportRows"]
                if fault == "detached":
                    linked.clear()
                elif fault == "moved":
                    linked[0]["row"] += 1
                else:
                    field = next(iter(linked[0]["fields"].values()))
                    if fault == "print":
                        field["print"] = True
                    else:
                        field["value"] = "008"
                with self.assertRaisesRegex(ValueError, "Reopened"):
                    real(changed, controls, originals, rows)
        for m in PROVIDERS:
            p = generate(m, 2, "clean_shuffled")[0]
            add(p, "Delivery.csv", "Invoice Number,Route\nINV-0000,007\n")
            with patch.object(directory, "verify_reopened", side_effect=inspect) as verify:
                roundtrip(m,p)
                self.assertTrue(verify.called)

    def test_same_name_customer_and_supplier(self):
        # This company buys from and sells to the same business on the same day.
        for m in PROVIDERS:
            with self.subTest(provider=m.__name__):
                p = generate(m, 4, "clean_shuffled")[0]
                xero = m is xero_files
                party = "Total for Services"
                ref = "B-0000" if xero else "BP-0000"

                def trial(rows):
                    for row in rows[1:]:
                        if row[0] in ("200", "Accounts Payable"):
                            row[2] = "1525.01"
                        if row[0] in ("100", "Checking"):
                            row[1] = "642639.71"

                def journal(rows):
                    pay = ["4" if xero else "T4", "2021-02-03",
                           "Payable Payment" if xero else "Bill Payment", party, ref]
                    rows.append(pay + ["200" if xero else "Accounts Payable", "100", ""])
                    rows.append(pay + ["100" if xero else "Checking", "", "100"])

                def allocations(rows):
                    if xero:
                        rows.append(["4", "B-0000", "100", "00B0", party])
                    else:
                        rows[0][5] = "Contact"
                        rows.append([ref, "B-0000", "100", "T4", "T3", party, "2021-02-03"])

                def bills(rows):
                    rows[1][rows[0].index("AmountDue")] = "1525.01"

                def bank(rows):
                    rows[0].extend(["Vendor", "Bill Number"])
                    for row in rows[1:]:
                        if row[3] == "Yes":
                            row[4] = "642639.71"
                        row.extend(["", ""])
                        rows.append([row[0], ref, *row[2:6], party, "B-0000"])

                table(p, "Trial", trial)
                table(p, "Journal", journal)
                table(p, "Bank", bank)
                table(p, "Allocations" if xero else "Payments", allocations)
                if xero:
                    table(p, "Bills", bills)
                add(p, "Supplier.csv", "Bill Payment Reference,Bill Number,Vendor,Code\n"
                    f"{ref},B-0000,{party},007\n")
                state = roundtrip(m, p)
                acts = {a["kind"]: a for a in state["acts"]}
                self.assertEqual(acts["Bill"]["balance"], 152501)
                self.assertEqual(acts["Payment"]["links"][0]["id"], acts["Bill"]["id"])
                self.assertEqual(acts["Payment"]["contact"], acts["Bill"]["contact"])
                self.assertNotEqual(acts["Payment"]["contact"], acts["Receipt"]["contact"])
                self.assertFalse(acts["Receipt"]["detail"].get("reportRows"))
                fields = acts["Payment"]["detail"]["reportRows"][0]["fields"]
                self.assertEqual([f["value"] for f in fields.values()], ["007"])

    def test_continue_work_after_restore(self):
        def inspect(path):
            def view():
                return operations.snapshot(path, "2019-01-01", "2025-12-31")
            state = view()
            bank = next(a["id"] for a in state["accounts"] if a["name"] == "Checking")
            cash = state["reports"]["cash"]["closing"]
            for kind, target, sign in (("Receipt", "Invoice", 1), ("Payment", "Bill", -1)):
                doc = next(a for a in state["acts"] if a["kind"] == target)
                value = money(doc["balance"])
                request = dict(op="post", kind=kind, amount=value, bank=bank, contact=doc["contact"],
                               day="2025-01-02", allocations=[dict(id=doc["id"], amount=value)],
                               version=state["company"]["version"], request="after-import-" + kind)
                # Both failures must roll back before the valid payment can reuse this version.
                other = next(a["contact"] for a in state["acts"] if a["contact"] != doc["contact"])
                for amt, party in ((money(doc["balance"] + 1), doc["contact"]), ("0.01", other)):
                    invalid = dict(request, amount=amt, contact=party,
                                   allocations=[dict(id=doc["id"], amount=amt)])
                    with self.assertRaises(ValueError):
                        operations.mutate(path, invalid)
                    after = view()
                    self.assertEqual(after["company"]["version"], state["company"]["version"])
                    self.assertEqual(after["acts"], state["acts"])
                    self.assertEqual(after["reports"]["cash"]["closing"], cash)
                uid = operations.mutate(path, request)
                self.assertEqual(operations.mutate(path, request), uid)
                state = view()
                cash += sign * doc["balance"]
                acts = {a["id"]:a for a in state["acts"]}
                self.assertEqual(acts[uid]["balance"], 0)
                self.assertEqual(acts[doc["id"]]["balance"], 0)
                self.assertEqual(acts[uid]["links"][0]["id"], doc["id"])
                self.assertEqual(state["reports"]["cash"]["closing"], cash)
                operations.check(path)
            self.assertEqual(len(state["acts"]), 5)
        for m in PROVIDERS:
            with self.subTest(provider=m.__name__):
                roundtrip(m, generate(m, 4, "clean_shuffled")[0], inspect, writable=True)


    def test_partial_then_final_payment_after_restore(self):
        """Settling one document must preserve the source and the other open balances."""
        def inspect(path):
            def reopen():
                return operations.snapshot(path, "2021-01-01", "2025-12-31")

            state = reopen()
            bank = next(a["id"] for a in state["accounts"] if a["name"] == "Checking")
            trial = {a["name"]: a["net"] for a in state["reports"]["trial"]}
            earnings = state["reports"]["bs"]["Earnings"]
            for kind, target, account, sign in (
                ("Receipt", "Invoice", "Accounts Receivable", 1),
                ("Payment", "Bill", "Accounts Payable", -1),
            ):
                doc = max((a for a in state["acts"] if a["kind"] == target), key=lambda a: a["balance"])
                remaining = doc["balance"]
                self.assertGreater(remaining, 1)
                for index, amount in enumerate((remaining // 2, remaining - remaining // 2)):
                    value = money(amount)
                    request = dict(op="post", kind=kind, amount=value, bank=bank, contact=doc["contact"],
                                   day="2025-01-02", allocations=[dict(id=doc["id"], amount=value)],
                                   version=state["company"]["version"], request=f"partial-{kind}-{index}")
                    uid = operations.mutate(path, request)
                    self.assertEqual(operations.mutate(path, request), uid)
                    after = reopen()
                    self.assertEqual(after["company"]["version"], state["company"]["version"] + 1)
                    self.assertEqual(len(after["acts"]), len(state["acts"]) + 1)
                    by_id = {a["id"]: a for a in after["acts"]}
                    remaining -= amount
                    self.assertEqual(by_id[uid]["links"][0]["id"], doc["id"])
                    self.assertEqual(by_id[doc["id"]]["balance"], remaining)
                    self.assertEqual(by_id[doc["id"]]["detail"], doc["detail"])
                    for other in state["acts"]:
                        if other["id"] != doc["id"]:
                            self.assertEqual(by_id[other["id"]]["balance"], other["balance"])
                    trial["Checking"] += sign * amount
                    trial[account] -= sign * amount
                    self.assertEqual({a["name"]: a["net"] for a in after["reports"]["trial"]}, trial)
                    self.assertEqual(after["reports"]["cash"]["closing"], trial["Checking"])
                    self.assertEqual(after["reports"]["bs"]["Earnings"], earnings)
                    operations.check(path)
                    state = after

        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__):
                payload = generate(provider, 734695303, "clean_evidence")[0]
                roundtrip(provider, payload, inspect, writable=True)

    def test_journal_matches_same_party_and_allocated_document(self):
        for provider in PROVIDERS:
            xero = provider is xero_files
            values = {"Customer ID": "00000000040", "Sales Invoice ID": "00I0" if xero else "T1",
                      "Transaction Date": "2021-02-03", "Payment ID": "001923" if xero else "T2",
                      "Payment Reference": "INV-0000" if xero else "R-0000"}
            for wrong in [None, *values]:
                with self.subTest(provider=provider.__name__, wrong=wrong):
                    p = generate(provider, 4, "clean_shuffled")[0]
                    column(p, "Contacts" if xero else "Customers", "Contact ID", values["Customer ID"])
                    if xero:
                        column(p, "Allocations", "Payment ID", values["Payment ID"])

                    def journal(rows):
                        rows[0].extend(values)
                        for row in rows[1:]:
                            if row[0] in ("T2", "2"):
                                row.extend(v if k != wrong else "2000-02-01" if k.endswith("Date") else "WRONG"
                                           for k, v in values.items())
                            else:
                                row.extend([""] * len(values))

                    table(p, "Journal", journal)
                    if wrong:
                        with self.assertRaisesRegex(ValueError, "conflict|match|different|wrong|ambiguous date"):
                            roundtrip(provider, p)
                        continue
                    column(p, "Bank", "Customer ID", values["Customer ID"])
                    column(p, "Bank", "Payment ID", values["Payment ID"])
                    ref = "Journal ID" if xero else "Transaction ID"
                    uid = "2" if xero else "T2"
                    add(p, "Detail.csv", f"{ref},Invoice Number,Customer ID,Zone\n"
                        f"{uid},INV-0000,00000000040,North\n")
                    receipt = next(a for a in roundtrip(provider, p)["acts"] if a["kind"] == "Receipt")
                    self.assertEqual([row["file"] for row in receipt["detail"]["reportRows"]], ["Detail.csv"])

    def test_xero_generated_id_does_not_override_original(self):
        p = generate(xero_files, 4, "clean_shuffled")[0]
        column(p, "Allocations", "Payment ID", "001923")
        add(p, "Detail.csv", "Payment ID,Zone\n001923,North\np2,South\n")
        with closing(archive.connect(":memory:")) as db:
            _, r = xero_files.save(db, p)
            self.assertEqual(r["reconciliation"]["Unmatched"], 1)
        column(p, "Bank", "Payment ID", "p2")
        with self.assertRaisesRegex(ValueError, "conflicting bank"):
            roundtrip(xero_files, p)

    def test_remembered_heading_cannot_consume_the_next_exports_first_invoice(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                def payload(body):
                    company = generate(provider, 6062814432, "clean_evidence")[0]
                    add(company, "Dispatch notes.csv", "Invoice Number,Route\n" + body)
                    return company

                def index(review):
                    return next(i for i, r in enumerate(review["reports"]) if r["file"] == "Dispatch notes.csv")

                banner = payload("Invoice Number,Box\nINV-0000,009\n")
                key, review = provider.save(db, banner)
                key, review = revise(db, dict(revisionOf=key, report=index(review), header=1,
                                               columns=["", ""], remember=True))
                self.assertEqual(provider.save(db, banner)[0], key)
                plain = payload("INV-0000,011\nINV-0001,012\n")
                key, review = provider.save(db, plain)
                i = index(review)
                self.assertEqual(review["reports"][i]["table"]["header"], 0)
                self.assertEqual([row["status"] for row in review["outcomes"][str(i)].values()],
                                 ["Linked", "Linked"])

                # Replacing the stale rule should also work when the next export grows.
                revise(db, dict(revisionOf=key, report=i, header=0, columns=["Field", "Field"],
                                remember=True))
                _, larger = provider.save(db, payload("INV-0000,011\nINV-0001,012\nINV-0002,013\n"))
                table = larger["reports"][index(larger)]["table"]
                self.assertEqual([f["match"] for f in table["fields"]], ["Field", "Field"])

    def test_replacing_items_invalidates_stale_explicit_matches(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                add(p, "Route.csv", "Route,Box\nNorth,012\n")
                key, review = provider.save(db, p)
                def index(review):
                    return next(i for i, r in enumerate(review["reports"]) if r["file"] == "Route.csv")
                target = next(k for k, name in review["targets"].items() if name.startswith("Item ·"))
                key, review = revise(db, dict(revisionOf=key, report=index(review), row=1, target=target))
                updated = next(f.copy() for f in p["files"] if f["name"].startswith(("Products", "Items")))
                digest = next(f["sha256"] for f in review["originals"] if f["name"] == updated["name"])
                body = base64.b64decode(updated["data"]).replace(b"Consult", b"Management")
                updated["data"] = base64.b64encode(body).decode()
                key, changed = provider.save(db, dict(p, capture=key, replaceOriginal=digest, files=[updated]))
                self.assertIn("Management", changed["targets"][target])
                self.assertEqual(changed["outcomes"][str(index(changed))]["1"]["status"], "Unmatched")
                self.assertTrue(next(iter(changed["changes"].values()))["needsReview"])
                _, fixed = revise(db, dict(revisionOf=key, report=index(changed), row=1, target=target))
                self.assertEqual(fixed["outcomes"][str(index(fixed))]["1"]["target"], target)

    def test_overlap_uses_corrected_values_and_column_roles(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                add(p, "North.csv", "Invoice Number,Route\nINV-0000,007\n")
                add(p, "South.csv", "Invoice Number,Route\nINV-0000,008\n")
                key, review = provider.save(db, p)
                i = next(i for i, r in enumerate(review["reports"]) if r["file"] == "South.csv")
                ref, route = [f["id"] for f in review["reports"][i]["table"]["fields"]]
                target = review["outcomes"][str(i)]["1"]["target"]
                key, _ = revise(db, dict(revisionOf=key, report=i, row=1, target=target))
                key, overlap = revise(db, dict(revisionOf=key, report=i, row=1,
                                                values={ref: "INV-0000", route: "007"}))
                change = next(iter(overlap["changes"].values()))
                self.assertEqual(change["target"], target)
                self.assertEqual(change["values"], {route: "007"})
                self.assertEqual(overlap["reconciliation"]["Overlap"], 1)
                _, restored = revise(db, dict(revisionOf=key, report=i, row=1, values={route: "008"}))
                self.assertEqual(restored["reconciliation"]["Linked"], 2)
                self.assertFalse(next(iter(restored["changes"].values()))["values"])
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                for name, sep in (("First.csv", "\n"), ("Second.csv", "\r\n")):
                    add(p, name, sep.join(["Left,Right", "INV-0000,INV-0000", ""]))
                key, review = provider.save(db, p)
                for name, columns in (("First.csv", ["Invoice number", "Field"]),
                                      ("Second.csv", ["Field", "Invoice number"])):
                    i = next(i for i, r in enumerate(review["reports"]) if r["file"] == name)
                    key, review = revise(db, dict(revisionOf=key, report=i, columns=columns))
                self.assertEqual(review["reconciliation"]["Linked"], 2)

    def test_repeated_items_across_overlapping_reports(self):
        for provider in PROVIDERS:
            for counts in ((1, 2), (2, 1)):
                p = generate(provider, 4, "clean_shuffled")[0]
                for index, n in enumerate(counts):
                    add(p, f"Items{index}.csv", "Invoice Number,Description,Qty\n" + "INV-0000,Binder,1\n" * n)
                doc = next(a for a in roundtrip(provider, p)["acts"] if a["kind"] == "Invoice")
                self.assertEqual(len(doc["detail"]["reportRows"]), 2)

    def test_correcting_reference_invalidates_prior_selection(self):
        for provider in PROVIDERS:
            with closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                add(p, "Route.csv", "Invoice Number,Route\nINV-0000,North\n")
                key, review = provider.save(db, p)
                index = next(i for i, r in enumerate(review["reports"]) if r["file"] == "Route.csv")
                target = review["outcomes"][str(index)]["1"]["target"]
                field = review["reports"][index]["table"]["fields"][0]["id"]
                key, _ = revise(db, dict(revisionOf=key, report=index, row=1, target=target))
                _, review = revise(db, dict(revisionOf=key, report=index, row=1, target=target,
                                            values={field: "INV-9999"}))
                self.assertEqual(review["outcomes"][str(index)]["1"]["status"], "Unmatched")

    def test_reused_transaction_id_requires_same_destination(self):
        for provider in PROVIDERS:
            with closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                add(p, "Route.csv", "Route,Box\nNorth,012\n")
                key, review = provider.save(db, p)
                index = next(i for i, r in enumerate(review["reports"]) if r["file"] == "Route.csv")
                target = next(k for k, v in review["targets"].items() if v.startswith("Payment ·"))
                revise(db, dict(revisionOf=key, report=index, row=1, target=target, remember=True))
                _, same = provider.save(db, p)
                self.assertEqual(same["reconciliation"]["Linked"], 1)

                def swap(rows):
                    for row in rows[1:]:
                        for i, cell in enumerate(row):
                            if cell in ("INV-0000", "R-0000"):
                                row[i] = cell.replace("0000", "9999")

                for file in p["files"]:
                    table(p, file["name"], swap)
                _, changed = provider.save(db, p)
                self.assertIn(target, changed["targets"])
                self.assertEqual(changed["reconciliation"]["Unmatched"], 1)

    def test_linked_originals_survive_restore(self):
        from hashlib import sha256
        import io
        import zipfile
        from qbo_files.test_files import upload

        def zipped(name, data):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(name, data)
            return buf.getvalue()

        docx = zipped("word/document.xml", b"<document/>")
        data = {"INV-0000.docx": docx, "INV-0000.tiff": b"II*\x00", "INV-0000.webp": b"RIFF\x00WEBP"}
        for provider in PROVIDERS:
            p = generate(provider, 4, "clean_shuffled")[0]
            p["files"].extend([upload(name, body) for name, body in data.items() if not name.endswith(".webp")])
            p["files"].append(upload("docs.zip", zipped("archive/inner.zip", zipped("docs/INV-0000.webp", data["INV-0000.webp"]))))
            invoice = next(a for a in roundtrip(provider, p)["acts"] if a["kind"] == "Invoice")
            self.assertEqual({f["name"]: (f["id"], f["mime"]) for f in invoice["detail"]["sourceFiles"]},
                             {k: (sha256(v).hexdigest(), "application/octet-stream") for k, v in data.items()})

    def test_same_dates_across_report_formats(self):
        for provider in PROVIDERS:
            for order, date in (("MDY", "02/03/2021"), ("DMY", "03/02/2021")):
                with self.subTest(provider=provider.__name__, order=order):
                    p = generate(provider, 4, "clean_shuffled")[0]
                    p["dateOrder"] = order
                    for title in ("Journal", "Bank", "Payments" if provider is qbo_files else "Allocations"):
                        column(p, title, "Transaction Date", date)
                    self.assertEqual(len(roundtrip(provider, p)["acts"]), 3)
                    column(p, "Bank", "Txn Date", "2021-02-04")
                    with self.assertRaisesRegex(ValueError, "conflicting .*dates"):
                        roundtrip(provider, p)

    def test_xero_purchase_journal_native_invoice_fields(self):
        for label in ("Invoice ID", "Sales Invoice ID"):
            p = generate(xero_files, 4, "clean_shuffled")[0]

            def journal(rows):
                rows[0].append(label)
                for row in rows[1:]:
                    row.append("00B0" if row[0] == "3" else "")

            table(p, "Journal", journal)
            if label == "Invoice ID":
                self.assertEqual(len(roundtrip(xero_files, p)["acts"]), 3)
            else:
                with self.assertRaisesRegex(ValueError, "conflicting journal"):
                    roundtrip(xero_files, p)

    def test_payment_role_across_reports(self):
        for provider in PROVIDERS:
            xero = provider is xero_files
            reference = "INV-0000" if xero else "R-0000"
            for file in ("Bank", "Allocations" if xero else "Payments"):
                with self.subTest(provider=provider.__name__, file=file):
                    p = generate(provider, 4, "clean_shuffled")[0]
                    column(p, file, "Bill Payment Number", reference)
                    with self.assertRaisesRegex(ValueError, "conflicting bank|conflicting bill"):
                        roundtrip(provider, p)
            p = generate(provider, 4, "clean_shuffled")[0]
            add(p, "Vendor.csv", f"Bill Payment No,Dispatch\n{reference},007\n")
            add(p, "Customer.csv", f"Payment Reference,Dispatch\n{reference},009\n")
            with closing(archive.connect(":memory:")) as db:
                _, review = provider.save(db, p)
                self.assertEqual(review["reconciliation"]["Unmatched"], 1)
            receipt = next(a for a in roundtrip(provider, p)["acts"] if a["kind"] == "Receipt")
            self.assertEqual([r["file"] for r in receipt["detail"]["reportRows"]], ["Customer.csv"])

    def test_journal_amount_does_not_duplicate_payment(self):
        for provider in PROVIDERS:
            for heading in ("Transaction Date", "Txn Date"):
                with self.subTest(provider=provider.__name__, heading=heading):
                    p = generate(provider, 4, "clean_shuffled")[0]

                    def journal(rows):
                        rows[0][1] = heading
                        rows[0].extend(["Invoice Number", "Amount"])
                        for row in rows[1:]:
                            ref = "INV-0000" if row[0] in ("T1", "T2", "1", "2") else ""
                            row.extend([ref, row[6] or row[7]])

                    table(p, "Journal", journal)
                    receipt = next(a for a in roundtrip(provider, p)["acts"] if a["kind"] == "Receipt")
                    self.assertEqual(len(receipt["links"]), 1)
                    self.assertEqual(receipt["links"][0]["amount"], 64273971)

    def test_mapped_columns_are_financial_evidence(self):
        for provider in PROVIDERS:
            xero = provider is xero_files
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                table(p, "Journal", lambda rows: rows[0].__setitem__(1, "Calendar"))
                column(p, "Journal", "Check column", "DRAFT" if xero else "0.01")
                key, review = provider.save(db, p)
                index = next(i for i, r in enumerate(review["reports"]) if r["file"] == "Journal.csv")
                fields = review["reports"][index]["table"]["fields"]
                names = {"Calendar": "Date", "Check column": "Status" if xero else "Amount"}
                with self.assertRaisesRegex(ValueError, "approved posting|amount differs"):
                    revise(db, dict(revisionOf=key, report=index, columns=["Field"] * len(fields),
                                    native=[names.get(f["label"], "") for f in fields], remember=True))
                self.assertEqual(provider.save(db, p)[0], key)

    def test_corrected_bank_columns_are_reused(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(provider, 4, "clean_shuffled")[0]
                table(p, "Bank", lambda rows: rows[0].__setitem__(3, "Settled flag"))
                key, review = provider.save(db, p)
                index = next(i for i, r in enumerate(review["reports"]) if r["file"].startswith("Bank"))
                fields = review["reports"][index]["table"]["fields"]
                args = dict(revisionOf=key, report=index, columns=["Field"] * len(fields), remember=True)
                _, invalid = revise(db, dict(args, native=[""] * len(fields)))
                self.assertIn("blocked", invalid)
                corrected, result = revise(db, dict(args, native=[
                    "Cleared" if f["label"] == "Settled flag" else "" for f in fields]))
                self.assertNotIn("blocked", result)
                self.assertEqual(result["reports"][index]["kind"], "BankReconciliation")
                self.assertEqual(provider.save(db, p)[0], corrected)

    def test_changing_match_column_replaces_saved_link(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__), closing(archive.connect(":memory:")) as db:
                p = generate(provider, 1, "clean_shuffled")[0]
                add(p, "Route.csv", "Ticket,Town\nINV-0001,Berlin\n")
                key, review = provider.save(db, p)
                index = next(i for i, r in enumerate(review["reports"]) if r["file"] == "Route.csv")
                first, second = [next(k for k, v in review["targets"].items() if v.startswith("Invoice · " + number))
                                 for number in ("INV-0000", "INV-0001")]
                key, _ = revise(db, dict(revisionOf=key, report=index, row=1, target=first, remember=True))
                _, changed = revise(db, dict(revisionOf=key, report=index, remember=True,
                                             columns=["Invoice number", "Field"]))
                _, repeated = provider.save(db, p)
                for result in (changed, repeated):
                    self.assertEqual(result["outcomes"][str(index)]["1"]["target"], second)
