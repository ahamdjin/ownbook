"""Synthetic report backup, recovery and restoration without network access."""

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
from tests.test_qbo_aging import AgingSource
from tests.test_qbo_backup import ENV, FILE, START, END, Source, response
from tests.test_qbo_reads import failure


class Retried(AgingSource):
    attempted = False

    def __call__(self, path, params, accept="application/json"):
        if path == "reports/AgedReceivables" and not self.attempted:
            self.attempted = True
            raise failure(503)
        return super().__call__(path, params, accept)


class InterruptedReports(Source):
    def __call__(self, path, params, accept="application/json"):
        if path == "reports/TransactionList" and "transaction_type" not in params:
            first, last = params["start_date"], params["end_date"]
            if first != START:
                raise InterruptedError
            header = dict(
                ReportName="TransactionList", StartPeriod=first, EndPeriod=last
            )
            if last == END:
                header.update(Option=[dict(Name="Truncated", Value="true")])
                return response(dict(Header=header, Rows={"Row": []}))
            return response(
                dict(
                    Header=header,
                    Rows=dict(Row=[dict(ColData=[dict(value="Survived")])]),
                )
            )
        return super().__call__(path, params, accept)


def row(receipt, name):
    return next(r for r in receipt["coverage"] if r["name"] == name)


class ReportEvidence(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch("qbo_reads.sleep"))

    def backup(self, source):
        with patch.object(b, "connection", return_value=source):
            return b.backup(self.db, "123", "sandbox", START, END, self.root / "none")[
                0
            ]

    def recover(self):
        with self.assertRaises(InterruptedError):
            self.backup(InterruptedReports())
        return recovery.recover(self.db, recovery.pending(self.db)[0]["id"])[0]

    def test_retry_restores_with_originals(self):
        key = self.backup(Retried())
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            item = row(json.loads(z.read("receipt.json")), "AgedReceivables")
            trace = item["reportEvidence"]
            self.assertTrue(trace["consistent"])
            self.assertEqual(trace["matched"], 1)
            self.assertEqual(
                [(a["status"], a["outcome"]) for a in trace["attempts"]],
                [(503, "QuickBooks error"), (200, "Saved period")],
            )
            self.assertIn(b"Browse/Reports/index.html", z.read("Start here.html"))
            index = z.read("Browse/Reports/index.html").decode()
            for a in trace["attempts"]:
                self.assertIn("../../capture/" + a["path"], index)
            self.assertEqual(
                z.read("capture/" + trace["attempts"][0]["path"]),
                failure(503).response.content,
            )
        with closing(archive.connect(self.root / "restored.sqlite")) as restored:
            portable.import_zip(restored, stream, key)
            aging = import_review.verify_workspace(restored, key, self.root)["aging"]
            self.assertEqual(aging["Customer"]["summary"]["state"], "matched")

    def test_altered_copies_flagged_and_controls_blocked(self):
        key = self.backup(AgingSource())
        folder = self.root / "changed"
        capture.restore(self.db, key, folder)
        for name in (
            "TrialBalance",
            "OpeningTrialBalance",
            "AgedReceivables",
            "ProfitAndLoss",
        ):
            with self.subTest(name=name):
                path = folder / q.filename(name)
                orig = path.read_bytes()
                data = json.loads(orig)
                data["Header"]["Time"] = "changed"
                path.write_text(json.dumps(data) + "\n")
                altered = b.c.store(self.db, b.c.QBO, folder)
                path.write_bytes(orig)
                item = row(import_review.review(self.db, altered)["receipt"], name)
                self.assertEqual(item["state"], "unverified")
                self.assertFalse(item["reportEvidence"]["consistent"])
                if name != "ProfitAndLoss":
                    with self.assertRaisesRegex(ValueError, "original response"):
                        q.convert(self.db, altered)
                portable.write_zip(self.db, altered, io.BytesIO())

    def test_interrupted_split_keeps_only_selected_period(self):
        key = self.recover()
        page = import_review.review(self.db, key, "transaction_list.jsonl", "Survived")
        self.assertEqual(page["total"], 1)
        item = row(page["receipt"], "TransactionList")
        self.assertEqual(item["state"], "partial")
        trace = item["reportEvidence"]
        self.assertTrue(trace["consistent"])
        self.assertEqual(
            [a["outcome"] for a in trace["attempts"]],
            ["Incomplete response", "Saved period"],
        )
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            self.assertIn(b"Incomplete response", z.read("Browse/Reports/index.html"))
        with self.assertRaisesRegex(ValueError, "Interrupted record capture"):
            q.convert(self.db, key)
