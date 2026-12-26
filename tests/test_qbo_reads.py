"""Synthetic interruptions and recovery. Never contact a real company."""

import io
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import archive
import import_review
import portable
import qbo_backup as b
import qbo_migration as q
import qbo_reads
from tests.test_qbo_backup import ENV, FILE, END, PDF, response
from tests.test_qbo_history import FROM, History


def failure(status, message="unavailable"):
    r = response({"Fault": {"Error": [{"Message": message}]}})
    r.status_code = status
    return requests.HTTPError("secret", response=r)


class Interrupted(History):
    def __init__(self, blocked=False):
        super().__init__()
        self.blocked = blocked
        self.positions = []
        self.pdf_tries = 0

    def __call__(self, path, params, accept="application/json"):
        if path == "query" and "FROM Customer " in params["query"]:
            pos = int(params["query"].split("STARTPOSITION ")[1].split()[0])
            self.positions.append(pos)
            if self.positions == [1, 3]:
                raise requests.exceptions.ChunkedEncodingError("secret")
            if self.positions == [1, 3, 3]:
                return response(b'{"QueryResponse":')
            payload = super().__call__(path, params, accept).json()
            page = payload["QueryResponse"]
            page["Customer"] = page["Customer"][:2]
            page["maxResults"] = len(page["Customer"])
            return response(payload)
        if path == "invoice/10/pdf":
            self.pdf_tries += 1
            if self.pdf_tries == 1:
                return response(PDF[:-7])
        if path == "reports/GeneralLedger":
            start, end = params["start_date"], params["end_date"]
            if self.blocked and start <= "2026-02-14" <= end:
                raise failure(400, "Report too large")
            if start == FROM and end == END:
                data = super().__call__(path, params, accept).json()
                data["Header"]["Option"] = [dict(Name="Truncated", Value="true")]
                return response(data)
        return super().__call__(path, params, accept)


class Recovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.wait = self.enterContext(patch.object(qbo_reads, "sleep"))
        self.src = Interrupted()
        self.enterContext(patch.dict("os.environ", ENV))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(b, "connection", return_value=self.src))

    def save(self):
        return b.backup(self.db, "123", "sandbox", FROM, END, self.root / "unused")

    def test_split_and_reopen(self):
        key, meta = self.save()
        self.assertEqual(self.src.positions, [1, 3, 3, 3])
        self.assertEqual(meta["counts"]["Customer"], 3)
        self.assertEqual(self.src.pdf_tries, 2)
        self.assertEqual(meta["documents"]["requested"], meta["documents"]["saved"])
        gl = meta["datasets"]["GeneralLedger"]
        self.assertEqual(len(gl["responses"]), 4)
        self.assertEqual(len(gl["windows"]), 3)
        self.assertEqual(meta["counts"]["JournalReport"], 2)
        self.assertEqual(gl["state"], "saved")
        out = io.BytesIO()
        portable.write_zip(self.db, key, out)
        new = self.enterContext(closing(archive.connect(self.root / "restored.sqlite")))
        out.seek(0)
        portable.import_zip(new, out, key)
        report = import_review.verify_workspace(new, key, self.root)
        self.assertEqual(report["journals"], 5)
        self.assertEqual(report["open_invoices_usd"], "3349.99")
        self.assertEqual(report["open_bills_usd"], "150.00")

    def test_irrecoverable_day(self):
        self.src.blocked = True
        key, meta = self.save()
        receipt = import_review.review(self.db, key)["receipt"]
        row = next(r for r in receipt["coverage"] if r["name"] == "GeneralLedger")
        self.assertEqual(row["state"], "partial")
        self.assertEqual(len(row["errors"]), 1)
        self.assertEqual(row["errors"][0]["start"], "2026-02-14")
        self.assertEqual(row["errors"][0]["end"], "2026-02-14")
        self.assertGreater(len(row["windows"]), 2)
        self.assertNotIn("secret", str(receipt))
        self.assertRaisesRegex(
            ValueError, "General ledger .*2026-02-14", q.convert, self.db, key
        )
        portable.write_zip(self.db, key, io.BytesIO())

    def test_mismatch_and_overlap_refused(self):
        for change in ("gap", "overlap", "altered", "missing"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                src = Interrupted()
                meta = b.Capture(root, "123", "sandbox", FROM, END, src).run()
                gl = meta["datasets"]["GeneralLedger"]
                last = gl["windows"][-1]
                if change == "altered":
                    path = root / last["path"]
                    data = json.loads(path.read_bytes())
                    data["Header"]["Time"] = "changed"
                    path.write_text(json.dumps(data))
                elif change == "missing":
                    gl["windows"].pop()
                else:
                    last["start"] = "2026-03-04" if change == "gap" else "2026-02-27"
                    gl["responses"][-1]["params"]["start_date"] = last["start"]
                (root / "source.json").write_text(json.dumps(meta))
                key = b.c.store(self.db, b.c.QBO, root)
                self.assertRaisesRegex(
                    ValueError,
                    "dates|original response|windows",
                    q.convert,
                    self.db,
                    key,
                )

    def test_rate_limit_and_persistent_throttling(self):
        e = failure(429)
        e.response.headers["Retry-After"] = "70"
        get = Mock(side_effect=[e, response({}), e, e])
        read = qbo_reads.Reads(get)
        read("query", {})
        self.wait.assert_called_once_with(70)
        self.assertRaises(requests.HTTPError, read, "query", {})
        self.assertRaisesRegex(ValueError, "rate limits", read, "query", {})
        self.assertEqual(get.call_count, 4)

    def test_server_failure_and_not_authorized(self):
        get = Mock(side_effect=[failure(503), response({}), failure(403)])
        read = qbo_reads.Reads(get)
        read("query", {})
        self.assertRaises(requests.HTTPError, read, "query", {})
        self.assertEqual(get.call_count, 3)
        self.wait.assert_called_once_with(1)

    def test_offline_stops_requests_and_explains_file_fallback(self):
        get = Mock(side_effect=requests.ConnectionError("NameResolutionError private"))
        read = qbo_reads.Reads(get)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "DNS.*import") as result:
                read("query", {})
            self.assertNotIn("private", str(result.exception))
        self.assertEqual(get.call_count, 3)

    def test_snapshot_not_split(self):
        get = Mock(side_effect=failure(413))
        capture = b.Capture(self.root, "123", "sandbox", FROM, END, get)
        capture.dataset("TrialBalance", True)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(
            capture.meta["datasets"]["TrialBalance"]["state"], "unavailable"
        )

    def test_partial_list_keeps_first_page(self):
        get = Mock(
            side_effect=[
                response(
                    {"QueryResponse": {"Customer": [{"Id": "1"}], "totalCount": 2}}
                ),
                failure(503),
                failure(503),
                failure(503),
            ]
        )
        capture = b.Capture(self.root, "123", "sandbox", FROM, END, get)
        capture.dataset("Customer")
        info = capture.meta["datasets"]["Customer"]
        self.assertEqual(
            (info["state"], info["count"], info["sourceCount"]), ("partial", 1, 2)
        )
        self.assertEqual(info["errors"], [dict(position=2, reason="HTTP 503")])

    def test_never_replay_oauth(self):
        error = failure(503)
        error.request = requests.Request(
            "POST", "https://example.invalid/token"
        ).prepare()
        get = Mock(side_effect=error)
        capture = b.Capture(self.root, "123", "sandbox", FROM, END, get)
        for name in ("TrialBalance", "JournalReport"):
            capture.dataset(name, True)
            info = capture.meta["datasets"][name]
            self.assertEqual(info["state"], "unavailable")
            self.assertFalse(info["responses"])
            self.assertNotIn("secret", str(info))
        self.wait.assert_not_called()
        self.assertEqual(get.call_count, 1)

    def test_recover_read_timeout(self):
        def get(path, params):
            if params["start_date"] == FROM and params["end_date"] == END:
                raise requests.ReadTimeout("secret")
            return self.src(path, params)

        capture = b.Capture(self.root, "123", "sandbox", FROM, END, get)
        capture.dataset("GeneralLedger", True)
        info = capture.meta["datasets"]["GeneralLedger"]
        self.assertEqual(info["state"], "saved")
        self.assertEqual(len(info["windows"]), 2)
        self.assertNotIn("secret", str(info))
        self.wait.assert_called_once_with(1)
