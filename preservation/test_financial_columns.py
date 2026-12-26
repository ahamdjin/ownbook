"""Cross-provider manual import, backup restore and reopened working data."""
import base64
from contextlib import closing
import csv
import io
from pathlib import Path
import tempfile
import unittest

import archive
import company_sources
import import_review
from tests.generated_companies import exercise, generate, qbo_files, xero_files, roundtrip
from .mapping import scope

PROVIDERS = (qbo_files, xero_files)


def table(payload, prefix, mutate):
    file = next(f for f in payload["files"] if f["name"].startswith(prefix))
    rows = list(csv.reader(io.StringIO(base64.b64decode(file["data"]).decode())))
    mutate(rows)
    data = io.StringIO()
    csv.writer(data).writerows(rows)
    file["data"] = base64.b64encode(data.getvalue().encode()).decode()


def column(payload, name, label, value):
    def append(rows):
        for n, row in enumerate(rows):
            row.append(value if n else label)
    table(payload, name, append)


class FinancialColumns(unittest.TestCase):
    def test_contradictions(self):
        for provider in PROVIDERS:
            for mode in ("draft_document", "nonposting", "paid_flag", "conflicting_gross",
                         "journal_net", "wrong_closing", "statement_sides", "trial_footer",
                         "paid_alias", "issue_date"):
                with self.subTest(provider=provider.__name__, mode=mode):
                    self.assertEqual(exercise(provider, 2, mode), "rejected")

    def test_preserve_customer_text_and_validate_owner(self):
        for provider, name in zip(PROVIDERS, ("Customers", "Contacts")):
            with self.subTest(provider=provider.__name__):
                p = generate(provider, 2, "clean_shuffled")[0]
                column(p, name, "Company Name", "ABC Trading LLC")
                column(p, name, "Custom Field: Dispatch", "  0008  ")
                state = roundtrip(provider, p)
                contact = next(c for c in state["contacts"] if c["kind"] == "Customer")
                fields = {v["label"]: v["value"] for v in contact["custom"].values()}
                self.assertEqual(fields["Dispatch"], "  0008  ")
                self.assertEqual(fields["Company Name"], "ABC Trading LLC")
                column(p, name, "Company ID", "9999999")
                with self.assertRaisesRegex(ValueError, "different company"):
                    roundtrip(provider, p)

    def test_supported_dates_and_consistent_evidence(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__):
                p = generate(provider, 2, "clean_shuffled")[0]
                t = "Open Invoices" if provider is qbo_files else "Invoices"
                column(p, t, "Total Amount", "999.99")
                column(p, t, "Is Paid", "No")
                column(p, t, "Paid Amount", "221.63")
                column(p, t, "Approval Status", "Approved")
                column(p, "Bank", "Credit", "221.63")
                column(p, "Bank", "Debit", "0")
                column(p, "Journal", "Posting", "Yes")
                p["dateOrder"] = "DMY"
                for f in p["files"]:
                    raw = base64.b64decode(f["data"]).replace(b"2026-11-10", b"10 Nov 2026")
                    f["data"] = base64.b64encode(raw).decode()
                state = roundtrip(provider, p)
                invoice = next(a for a in state["acts"] if a["kind"] == "Invoice")
                self.assertEqual((invoice["day"],invoice["balance"]), ("2026-11-10",77836))
                self.assertEqual(state["reports"]["cash"]["closing"],22163)

    def test_more_control_spellings(self):
        for provider, name in zip(PROVIDERS, ("Open Invoices", "Invoices")):
            for label, value, reason in (
                ("Is Posted", "False", "posting"),
                ("Approval Status", "Pending", "approved"),
                ("Payment Status", "Not Approved", "approved"),
                ("Paid Date", "2026-11-10", "paid date"),
                ("Amount Refunded", "1.00", "refund"),
                ("Original Amount", "999.98", "total"),
                ("Invoice Amount", "999.98", "total"),
                ("Invoice Balance", "778.35", "open"),
                ("Money Out", "221.63", "bank"),
                ("Debit", "221.63", "bank"),
            ):
                with self.subTest(provider=provider.__name__, label=label):
                    p = generate(provider, 2, "clean_shuffled")[0]
                    column(p, "Bank" if reason == "bank" else name, label, value)
                    with self.assertRaisesRegex(ValueError, reason):
                        roundtrip(provider, p)

    def test_corresponding_bank_columns(self):
        for provider in PROVIDERS:
            with self.subTest(provider=provider.__name__):
                p = generate(provider, 2, "clean_shuffled")[0]
                for label, value in (("Deposit", "221.63"), ("Credit", "221.63"), ("Money Out", "0")):
                    column(p, "Bank", label, value)
                self.assertEqual(roundtrip(provider, p)["reports"]["cash"]["closing"], 22163)
                column(p, "Bank", "Money In", "221.62")
                with self.assertRaisesRegex(ValueError, "bank deposit"):
                    roundtrip(provider, p)

    def test_only_uuid_spelling_is_case_insensitive(self):
        p = generate(xero_files, 2, "clean_shuffled")[0]
        p["companyId"] = "North-A"
        column(p, "Journal", "OrganisationID", "north-a")
        with self.assertRaisesRegex(ValueError, "different company ID"):
            roundtrip(xero_files, p)
        self.assertNotEqual(scope({"tenantId": "North-A"}), scope({"tenantId": "north-a"}))

    def test_case_variants_share_a_workspace_and_mapping(self):
        uid = "abcdabcd-abcd-4abc-8abc-abcdef987654"
        with tempfile.TemporaryDirectory() as d, closing(archive.connect(":memory:")) as db:
            candidates = {}
            for i, value in enumerate((uid, uid.upper())):
                p = generate(xero_files, 2, "clean_shuffled")[0]
                p["companyId"] = value
                column(p, "Journal", "OrganisationID", uid)
                if i:
                    p["company"] += " Ltd"
                key, review = xero_files.save(db, p)
                self.assertFalse(review.get("blocked"))
                import_review.verify_workspace(db, key, Path(d))
                snap = db.execute("SELECT snapshot FROM workspace_checks WHERE capture=?", (key,)).fetchone()[0]
                c, _ = archive.read(db, snap)
                candidates[snap] = (None,snap,None,dict(_company_key=company_sources.identity(db,c)))
            a,b = candidates
            index = company_sources.WorkspaceIndex([dict(_snapshot=a, _binding=candidates[a][-1]["_company_key"],
                                                         name="First",id="book")], candidates)
            with self.assertRaisesRegex(ValueError, "already has a workspace"):
                index.check(b,None)
            index.check(b, "book")
            index.books[0]["_binding"] = "legacy-uppercase-binding"
            with self.assertRaisesRegex(ValueError, "already has a workspace"):
                index.check(b, None)
            self.assertEqual(scope({"tenantId":uid}), scope({"tenantId":uid.upper()}))
