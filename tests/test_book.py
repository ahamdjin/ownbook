import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import archive
import book
from tests.test_archive import C, J

ROLES = json.loads((archive.ROOT / "examples/accounts.json").read_text())


class BookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "book.sqlite"
        self.db = archive.connect(":memory:")
        self.addCleanup(self.db.close)
        self.key = archive.ingest(self.db, "journal-v1", J, C)

    def build(self):
        return book.build(self.db, self.key, ROLES, self.path, True)

    def test_reopen_no_duplicate_or_second_book(self):
        summary = self.build()
        self.assertEqual(
            (summary["journals"], summary["source_lines"], summary["ledger_postings"]),
            (6, 13, 14),
        )
        self.assertTrue(summary["beancount_checked"])
        self.assertEqual(summary["debits_usd"], "24200.00")
        self.assertEqual(summary["credits_usd"], "24200.00")
        before = self.path.read_bytes()
        self.assertEqual(summary, self.build())
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with book.readonly(self.path) as db:
            self.assertEqual(
                db.execute(
                    "SELECT original_name FROM archive_accounts ORDER BY original_name"
                ).fetchall(),
                [(name,) for name in sorted(ROLES)],
            )
            self.assertEqual(
                db.execute('SELECT count(*) FROM "transaction"').fetchone(), (6,)
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM ledger").fetchone(), (14,)
            )

    def test_reject_damaged_original(self):
        self.db.execute("UPDATE lines SET credit=credit+1")
        with self.assertRaisesRegex(ValueError, "differ"):
            self.build()
        self.assertFalse(self.path.exists())

    def test_reject_mapping_or_wrong_snapshot(self):
        with self.assertRaisesRegex(ValueError, "account type"):
            book.build(self.db, self.key, {}, self.path)
        self.assertFalse(self.path.exists())
        self.build()
        before = self.path.read_bytes()
        other = archive.ingest(
            self.db, "journal-v1", J.replace(b"Site survey", b"More work"), C
        )
        with self.assertRaisesRegex(ValueError, "different snapshot"):
            book.build(self.db, other, ROLES, self.path)
        with self.assertRaisesRegex(ValueError, "mapping mismatch"):
            book.build(self.db, self.key, {**ROLES, "Rent": "BANK"}, self.path)
        self.assertEqual(before, self.path.read_bytes())

    def test_interrupt_after_engine_commit(self):
        original = book.post

        def stop(*args):
            original(*args)
            raise RuntimeError("interrupted")

        with (
            patch.object(book, "post", stop),
            self.assertRaisesRegex(RuntimeError, "interrupted"),
        ):
            self.build()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.build()["journals"], 6)

    def test_failed_audit_prevents_publication(self):
        with (
            patch.object(book, "audit", side_effect=ValueError("audit failed")),
            self.assertRaisesRegex(ValueError, "audit failed"),
        ):
            self.build()
        self.assertFalse(self.path.exists())
        with patch.object(book, "audit", side_effect=AssertionError):
            result = book.build(self.db, self.key, ROLES, self.path, False)
            self.assertFalse(result["beancount_checked"])

    def test_beancount_rejects_one_cent_even_when_journal_balances(self):
        data = {
            "from": "2026-02-01",
            "through": "2026-02-28",
            "transactions": 1,
            "movement": {"Cash": "20.01", "Fees": "-20.01"},
        }
        posted = {("T1", "2026-02-05"): [("Cash", 2000), ("Fees", -2000)]}
        with self.assertRaisesRegex(ValueError, "Beancount validation"):
            book.audit(data, {"Cash": "BANK", "Fees": "OPERATING_REVENUE"}, posted)

    def test_wrong_transaction_despite_equal_account_totals(self):
        self.build()
        with book.readonly(self.path) as db:
            t1, t2 = [
                x[0]
                for x in db.execute("""SELECT id FROM "transaction"
                WHERE transaction_no IN ('T102','T106') ORDER BY transaction_no""")
            ]
        db = sqlite3.connect(self.path)
        with db:
            db.execute(
                "UPDATE ledger SET transaction_id=CASE WHEN transaction_id=? THEN ? ELSE ? END WHERE transaction_id IN (?,?)",
                (t1, t2, t1, t1, t2),
            )
        db.close()
        with self.assertRaisesRegex(ValueError, "Posted amounts"):
            self.build()

    def test_multiyear_compound_and_untrusted_text(self):
        journal = b"""id,date,type,reference,name,memo,account,debit,credit
Y,2023-01-01,Sale,1,test,m,A,10.01,
Y,2023-01-01,Sale,1,test,m,B,4.24,
Y,2023-01-01,Sale,1,test,m,C,,7.00
Y,2023-01-01,Sale,1,test,m,D,,7.25
Z,2024-01-01,Sale,2,test,m,A,20.00,
Z,2024-01-01,Sale,2,test,m,D,,20.00
"""
        special = 'C\nplugin "never_import_this"'
        journal = journal.replace(b",C,,", b',"C\nplugin ""never_import_this""",,')
        c = {
            "company": "Demo",
            "from": "2023-01-01",
            "through": "2024-12-31",
            "currency": "USD",
            "transactions": 2,
            "lines": 6,
            "movement": {"A": "30.01", "B": "4.24", special: "-7", "D": "-27.25"},
        }
        key = archive.ingest(self.db, "journal-v1", journal, json.dumps(c).encode())
        roles = {
            "A": "BANK",
            "B": "BANK",
            special: "OPERATING_REVENUE",
            "D": "OPERATING_REVENUE",
        }
        result = book.build(self.db, key, roles, self.path, True)
        self.assertEqual(result["journals"], 2)
        self.assertTrue(result["beancount_checked"])
