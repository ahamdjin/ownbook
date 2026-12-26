"""Keep contradictory query pages and never silently promote them into a book."""

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import capture
import import_review
import portable
import qbo_backup as b
import qbo_migration as q
import qbo_recovery as recovery
from tests.test_qbo_backup import ENV, FILE, START, END, Source, response
from tests.test_qbo_reads import failure


class PagingCompany(Source):
    def __init__(self):
        super().__init__()
        self.offsets = []
        self.interrupt = False
        self.repeat = False
        self.fail = False

    def __call__(self, path, params, accept="application/json"):
        if path != "query" or "FROM Customer " not in params["query"]:
            return super().__call__(path, params, accept)
        query = params["query"]
        if query.startswith("SELECT COUNT"):
            raise failure(403)
        start = int(query.split("STARTPOSITION ")[1].split()[0])
        self.offsets.append(start)
        if self.fail and len(self.offsets) == 1:
            raise failure(503)
        if self.interrupt and start == 6:
            raise InterruptedError
        rows = self.rows["Customer"]
        changed = {
            **rows[1],
            "DisplayName": "Changed customer",
            "CustomField": [
                dict(DefinitionId="77", Name="Membership", StringValue="Blue team")
            ],
        }
        parts = {
            1: rows[:2],
            3: [changed, rows[2]],
            5: [dict(Id="D", DisplayName="Final customer")],
        }
        page = rows[:2] if self.repeat else parts.get(start, [])
        return response(
            dict(
                QueryResponse=dict(
                    Customer=page,
                    startPosition=start,
                    maxResults=len(page),
                    totalCount=5,
                )
            )
        )


class SavingPages(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.src = PagingCompany()
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(b, "connection", return_value=self.src))
        self.enterContext(patch("qbo_reads.sleep"))

    def save(self):
        return b.backup(self.db, "123", "sandbox", START, END, self.root / "unused")[0]

    def check_both_versions(self, key):
        review = import_review.review(self.db, key, "customer.jsonl", "Final customer")
        self.assertEqual(review["total"], 1)
        row = next(x for x in review["receipt"]["coverage"] if x["name"] == "Customer")
        self.assertEqual(
            (row["count"], row["state"], row["repeatedRows"]), (4, "partial", 1)
        )
        values = import_review.review(self.db, key, field_entries=True)
        version = next(
            v for v in values if v["values"].get("StringValue") == "Blue team"
        )
        self.assertEqual(version["file"], "page_variants.jsonl")
        self.assertEqual(version["pointer"], "/data/CustomField/0")
        data = import_review.review(
            self.db, key, "page_variants.jsonl", "Changed customer"
        )
        self.assertEqual(data["total"], 1)
        original = dict(capture.verified_files(self.db, key))
        records = list(map(json.loads, original["customer.jsonl"].splitlines()))
        self.assertEqual(len({r["Id"] for r in records}), 4)
        entry = json.loads(data["rows"][0])
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as bundle:
            page = bundle.read("Browse/Other/page_variants-1.html").decode()
            for which, expected in (("first", records[1]), ("repeat", entry["data"])):
                src = entry[which]
                self.assertIn("../../capture/" + src["path"], page)
                self.assertEqual(
                    json.loads(bundle.read("capture/" + src["path"]))["QueryResponse"][
                        "Customer"
                    ][src["row"] - 1],
                    expected,
                )
        with closing(archive.connect(self.root / "copy.sqlite")) as db:
            portable.import_zip(db, stream, key)
            portable.import_zip(db, stream, key)
            self.assertEqual(dict(capture.verified_files(db, key)), original)
            with self.assertRaisesRegex(
                ValueError, "Customers|Interrupted record capture"
            ):
                q.convert(db, key)

    def test_overlap_archive_and_search(self):
        key = self.save()
        self.assertEqual(self.src.offsets, [1, 3, 5, 6])
        self.check_both_versions(key)

    def test_recovery_deduplicates_without_losing_later_page(self):
        self.src.interrupt = True
        with self.assertRaises(InterruptedError):
            self.save()
        key, _ = recovery.recover(self.db, recovery.pending(self.db)[0]["id"])
        self.check_both_versions(key)

    def test_repeating_server_stops(self):
        self.src.repeat = True
        key = self.save()
        self.assertEqual(self.src.offsets, [1, 3, 5])
        files = dict(capture.verified_files(self.db, key))
        self.assertNotIn("page_variants.jsonl", files)
        self.assertEqual(len(files["customer.jsonl"].splitlines()), 2)
        self.assertIn(
            "no new records",
            json.dumps(
                json.loads(files["source.json"])["datasets"]["Customer"]["errors"]
            ),
        )

    def test_success_after_fault_retains_both_originals(self):
        self.src.fail = True
        files = dict(capture.verified_files(self.db, self.save()))
        attempts = json.loads(files["source.json"])["datasets"]["Customer"]["responses"]
        self.assertEqual([r["status"] for r in attempts[:2]], [503, 200])
        self.assertEqual(files[attempts[0]["path"]], failure(503).response.content)
        self.assertNotIn(b"secret", files["source.json"])

    def test_source_count_changes_do_not_discard_subsequent_records(self):
        class Moving(Source):
            def __call__(self, path, params, accept="application/json"):
                if path == "query" and "FROM Customer " in params["query"]:
                    n = int(params["query"].split("STARTPOSITION ")[1].split()[0])
                    rows = self.rows["Customer"][n - 1 : n]
                    return response(
                        dict(
                            QueryResponse=dict(
                                Customer=rows,
                                startPosition=n,
                                totalCount=2 if n == 1 else 3,
                            )
                        )
                    )
                return super().__call__(path, params, accept)

        with patch.object(b, "connection", return_value=Moving()):
            files = dict(capture.verified_files(self.db, self.save()))
        row = json.loads(files["source.json"])["datasets"]["Customer"]
        self.assertEqual((row["count"], row["state"]), (3, "partial"))
        self.assertIn("Source count changed", str(row["errors"]))
