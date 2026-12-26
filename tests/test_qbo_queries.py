"""Offline source counts, incomplete pagination and original page replay."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import import_review
import portable
import qbo_backup as b
import qbo_migration as q
from tests.test_qbo_backup import END, FILE, START, Source, response
from tests.test_qbo_reads import failure


class ShortPages(Source):
    def __init__(self):
        super().__init__()
        self.queries = []
        self.count = 3
        self.deny = False
        self.duplicate = False
        self.truncated = False
        self.rows["Customer"][-1]["Active"] = False

    def __call__(self, path, params, accept="application/json"):
        if path != "query" or "FROM Customer " not in params["query"]:
            return super().__call__(path, params, accept)
        query = params["query"]
        self.queries.append(query)
        if query.startswith("SELECT COUNT"):
            if self.deny:
                raise failure(403)
            return response({"QueryResponse": {"totalCount": self.count}})
        payload = super().__call__(path, params, accept).json()
        page = payload["QueryResponse"]
        page.pop("totalCount")
        page["Customer"] = page["Customer"][:2]
        if page["startPosition"] == 3:
            if self.duplicate:
                page["Customer"] = self.rows["Customer"][:1]
            if self.truncated:
                page["Customer"] = []
        page["maxResults"] = len(page["Customer"])
        return response(payload)


class QueryChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "db.sqlite")))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.src = ShortPages()
        self.folder = self.root / "source"
        self.folder.mkdir()
        self.capture = b.Capture(self.folder, "123", "sandbox", START, END, self.src)

    def save(self):
        self.meta = self.capture.run()
        return b.c.store(self.db, b.c.QBO, self.folder)

    def test_inactive_customer_after_short_page_survives_zip(self):
        key = self.save()
        self.assertEqual(len(self.src.queries), 3)
        self.assertEqual(
            self.src.queries[1],
            "SELECT COUNT(*) FROM Customer WHERE Active IN (true, false)",
        )
        self.assertIn("STARTPOSITION 3 ", self.src.queries[2])
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as bundle:
            receipt = json.loads(bundle.read("receipt.json"))
            row = next(r for r in receipt["coverage"] if r["name"] == "Customer")
            self.assertEqual(
                (row["countMethod"], row["sourceCount"], row["count"]), ("query", 3, 3)
            )
            path = self.meta["datasets"]["Customer"]["responses"][1]["path"]
            self.assertEqual(
                json.loads(bundle.read("capture/" + path)),
                {"QueryResponse": {"totalCount": 3}},
            )
        with closing(archive.connect(self.root / "restored.sqlite")) as restored:
            portable.import_zip(restored, stream, key)
            page = import_review.review(restored, key, "customer.jsonl", "No activity")
            self.assertEqual(page["total"], 1)
            self.assertFalse(json.loads(page["rows"][0])["Active"])
            self.assertEqual(
                import_review.verify_workspace(restored, key, self.root)["journals"], 5
            )

    def test_unreturned_record_blocks_book_but_preserves_two_rows(self):
        self.src.truncated = True
        key = self.save()
        receipt = import_review.review(self.db, key)["receipt"]
        row = next(r for r in receipt["coverage"] if r["name"] == "Customer")
        self.assertEqual(
            (row["state"], row["sourceCount"], row["count"]), ("partial", 3, 2)
        )
        self.assertRaisesRegex(
            ValueError, "Archive only.*Customers", q.convert, self.db, key
        )
        portable.write_zip(self.db, key, io.BytesIO())

    def test_duplicate_page_does_not_inflate_received_count(self):
        self.src.duplicate = True
        self.capture.dataset("Customer")
        row = self.capture.meta["datasets"]["Customer"]
        self.assertEqual((row["state"], row["count"]), ("partial", 2))
        self.assertIn("Repeated ID", row["errors"][0]["reason"])

    def test_denied_count_is_disclosed_without_losing_page(self):
        self.src.deny = True
        self.capture.dataset("Customer")
        row = self.capture.meta["datasets"]["Customer"]
        self.assertEqual((row["countMethod"], row["count"]), ("unavailable", 3))
        self.assertNotIn("sourceCount", row)
        self.assertIn("did not confirm", row["warnings"][0]["reason"])

    def test_no_count_probes_until_empty_and_reopens(self):
        self.src.deny = True
        key = self.save()
        self.assertIn("STARTPOSITION 4 ", self.src.queries[-1])
        self.assertEqual(self.meta["datasets"]["Customer"]["state"], "saved")
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 5
        )

    def test_empty_first_page_with_reported_customers_requires_review(self):
        self.src.rows["Customer"] = []
        self.capture.dataset("Customer")
        row = self.capture.meta["datasets"]["Customer"]
        self.assertEqual(
            (row["count"], row["sourceCount"], row["state"]), (0, 3, "unavailable")
        )

    def test_full_page_with_ambiguous_inline_count_checks_again(self):
        src = Source()
        src.rows["Customer"] = src.rows["Customer"][:2]
        self.capture.get.get = src
        with patch.object(b, "MAX_PAGE_SIZE", 2):
            self.capture.dataset("Customer")
        row = self.capture.meta["datasets"]["Customer"]
        self.assertEqual(
            (row["countMethod"], row["sourceCount"], row["state"]),
            ("query", 2, "saved"),
        )

    def test_zero_count_cannot_hide_returned_records(self):
        # Keep fetching despite a contradictory count, including the third customer.
        self.src.count = 0
        self.capture.dataset("Customer")
        row = self.capture.meta["datasets"]["Customer"]
        self.assertEqual(
            (row["state"], row["count"], row["sourceCount"]), ("partial", 3, 0)
        )

    def test_currency_does_not_use_count_query(self):
        def get(path, params):
            self.assertNotIn("COUNT", params["query"])
            return response({"QueryResponse": {"CompanyCurrency": [{"Id": "1"}]}})

        self.capture.get.get = get
        self.capture.dataset("CompanyCurrency")
        self.assertEqual(
            self.capture.meta["datasets"]["CompanyCurrency"]["countMethod"],
            "unsupported",
        )

    def test_rebuilt_inventory_cannot_hide_altered_records_or_evidence(self):
        self.save()
        info = self.meta["datasets"]["Customer"]
        for name, old, new in [
            ("customer.jsonl", "No activity", "Altered name"),
            (info["responses"][1]["path"], '"totalCount": 3', '"totalCount": 4'),
            (info["responses"][2]["path"], "No activity", "Altered name"),
            ("source.json", "STARTPOSITION 3 ", "STARTPOSITION 4 "),
        ]:
            with self.subTest(name=name):
                path = self.folder / name
                original = path.read_text()
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
                key = b.c.store(self.db, b.c.QBO, self.folder)
                self.assertRaisesRegex(
                    ValueError, "original QuickBooks query", q.convert, self.db, key
                )
                path.write_text(original)
