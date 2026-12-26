"""Stop the process during capture, reopen SQLite and prove offline recovery."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import import_review
import portable
import qbo_backup as b
import qbo_recovery as recovery
from tests.test_qbo_backup import START, END, ENV, FILE, Source, response, api, server, crm


class Interrupted(Source):
    def __init__(self, stop="invoice/10/pdf"):
        super().__init__()
        self.stop = stop
        self.abort = lambda: (_ for _ in ()).throw(InterruptedError())
        self.detail = []
        self.versions = {}
        for name in (*b.PDF_TYPES, "Attachable"):
            for row in self.rows.get(name, []):
                row["SyncToken"] = "1"
                self.versions[name.lower() + "/" + row["Id"]] = (name, row)

    def __call__(self, path, params, accept="application/json"):
        if path == self.stop:
            self.abort()
        if path in self.versions:
            self.detail.append(path)
            name, row = self.versions[path]
            return response({name: row})
        return super().__call__(path, params, accept)


def crash(path, stop):
    src = Interrupted(stop)
    src.abort = lambda: os._exit(91)
    with (
        patch.object(b, "connection", return_value=src),
        patch.object(b, "signed_file", return_value=FILE),
    ):
        b.backup(
            archive.connect(path),
            "123",
            "sandbox",
            START,
            END,
            Path(path).with_suffix(".token"),
        )


class InterruptedBackup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.books = self.root / "books"
        folder = self.books / "imports"
        folder.mkdir(parents=True)
        self.path = folder / "archive.sqlite"
        self.src = Interrupted(None)
        self.enterContext(patch.object(b, "connection", return_value=self.src))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(crm, "KEY", self.root / "no-crm"))
        self.enterContext(patch.dict(os.environ, ENV))
        self.db = self.enterContext(closing(archive.connect(self.path)))

    def stop(self, point="invoice/10/pdf"):
        child = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "from tests.test_qbo_recovery import crash; import sys; crash(*sys.argv[1:])",
                str(self.path),
                point,
            ],
            cwd=Path(__file__).resolve().parents[1],
            env=dict(os.environ, TMPDIR=str(self.root)),
            timeout=45,
        )
        self.assertEqual(child.returncode, 91)
        (run,) = recovery.pending(self.db)
        self.assertFalse(import_review.captures(self.db))
        return run

    def test_hard_stop_and_http_recovery(self):
        run = self.stop()
        self.assertTrue(run["recordsFinished"])
        self.assertEqual(run["savedFiles"], 2)
        with server.serve(self.books) as port:
            token = api.issue(self.books, "setup", "provision")

            def call(route, body=None, status=None):
                return server.http(
                    port, token, "/imports/" + route, body, status=status
                )

            self.assertEqual(call("interrupted"), [run])
            with (
                patch.dict(os.environ, {"QBO_CLIENT_ID": ""}),
                patch.object(b, "connection", side_effect=AssertionError),
            ):
                sealed = call("recover/" + run["id"], {})
            self.assertFalse(call("interrupted"))
            call("recover/" + run["id"], {}, 400)
            prev = sealed["id"]
            before = call("review/" + prev)["receipt"]
            self.assertEqual(before["documents"]["saved"], 2)
            self.assertEqual(len(before["documentErrors"]), 3)
            result = call("retry-files/" + prev, {})
            new = result["id"]
            self.assertNotEqual(new, prev)
            self.assertEqual(call("review/" + prev)["receipt"], before)
            self.assertEqual(
                self.src.calls, ["invoice/10/pdf", "invoice/11/pdf", "estimate/10/pdf"]
            )
            self.assertEqual(self.src.detail.count("invoice/10"), 2)
            final = call("review/" + new)["receipt"]
            self.assertEqual(final["documents"], dict(requested=5, saved=5))
            self.assertEqual(final["fileRecovery"]["parent"], sealed["capture"])
            self.assertEqual(call("verify/" + new, {})["journals"], 5)
            call("retry-files/" + new, {}, 400)
            stream = io.BytesIO(call("download/" + new))
            with closing(archive.connect(self.root / "offline.sqlite")) as restored:
                key = portable.import_zip(restored, stream, result["capture"])
                self.assertEqual(
                    import_review.verify_workspace(restored, key, self.root)[
                        "journals"
                    ],
                    5,
                )
                with self.assertRaisesRegex(ValueError, "Only local"):
                    recovery.retry_files(restored, key, "123", self.root / "none")
            with self.assertRaisesRegex(ValueError, "Only local"):
                recovery.retry_files(
                    self.db, sealed["capture"], "456", self.root / "none"
                )

    def test_mid_record_capture_is_archived_only(self):
        run = self.stop("reports/TrialBalance")
        self.assertFalse(run["recordsFinished"])
        key, meta = recovery.recover(self.db, run["id"])
        self.assertTrue(meta["incompleteRecords"])
        receipt = import_review.review(self.db, key)["receipt"]
        self.assertTrue(receipt["incompleteRecords"])
        self.assertEqual(meta["counts"]["Invoice"], 2)
        self.assertFalse(recovery.retry_allowed(self.db, key, "123"))
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with closing(archive.connect(self.root / "reopened.sqlite")) as restored:
            portable.import_zip(restored, stream, key)
            self.assertEqual(
                dict(b.c.verified_files(self.db, key)),
                dict(b.c.verified_files(restored, key)),
            )
            with self.assertRaisesRegex(ValueError, "Interrupted record capture"):
                import_review.verify_workspace(restored, key, self.root)

    def test_missing_checkpoint_bytes(self):
        run = self.stop()
        with self.db:
            self.db.execute("DELETE FROM qbo_chunks WHERE seq=3")
        with self.assertRaisesRegex(ValueError, "Damaged recovery"):
            recovery.recover(self.db, run["id"])
        self.assertFalse(import_review.captures(self.db))
        self.assertEqual(recovery.pending(self.db), [run])

    def test_version_check_and_interrupted_retry(self):
        self.src.stop = "payment/12/pdf"
        with self.assertRaises(InterruptedError):
            b.backup(self.db, "123", "sandbox", START, END, self.root / "none")
        key, _ = recovery.recover(self.db, recovery.pending(self.db)[0]["id"])
        self.src.rows["Payment"][0]["SyncToken"] = "2"
        self.src.stop = "invoice/11/pdf"
        with self.assertRaises(InterruptedError):
            recovery.retry_files(self.db, key, "123", self.root / "none")
        (run,) = recovery.pending(self.db)
        key2, _ = recovery.recover(self.db, run["id"])
        self.src.stop = None

        def changed(path, params, *args):
            if path == "invoice/11/pdf":
                self.src.versions["invoice/11"][1]["SyncToken"] = "3"
            return self.src(path, params, *args)

        with patch.object(b, "connection", return_value=changed):
            final, meta = recovery.retry_files(self.db, key2, "123", self.root / "none")
        self.assertEqual(self.src.calls.count("invoice/10/pdf"), 1)
        self.assertNotIn("payment/12/pdf", self.src.calls)
        self.assertEqual(meta["documents"]["saved"], 3)
        docs = import_review.review(self.db, final)["receipt"]["documentErrors"]
        self.assertEqual(
            {x["name"] for x in docs}, {"Invoice-11.pdf", "Payment-12.pdf"}
        )
        self.assertTrue(all("changed" in x["reason"] for x in docs))
        self.assertEqual(
            import_review.verify_workspace(self.db, final, self.root)["journals"], 5
        )

    def test_mutual_exclusion(self):
        with recovery.writer(self.db):
            with self.assertRaisesRegex(ValueError, "already running"):
                with recovery.writer(self.db):
                    self.fail()

    def test_completed_pages_of_interrupted_list_are_searchable(self):
        def second_page(path, params, *extra):
            if path == "query" and "FROM Customer " in params["query"]:
                if "STARTPOSITION 2 " in params["query"]:
                    raise InterruptedError
                return response(
                    dict(
                        QueryResponse=dict(
                            Customer=[dict(Id="1", DisplayName="Before shutdown")],
                            startPosition=1,
                            maxResults=1,
                            totalCount=3,
                        )
                    )
                )
            return self.src(path, params, *extra)

        with (
            patch.object(b, "connection", return_value=second_page),
            self.assertRaises(InterruptedError),
        ):
            b.backup(self.db, "123", "sandbox", START, END, self.root / "none")
        key, meta = recovery.recover(self.db, recovery.pending(self.db)[0]["id"])
        self.assertEqual(meta["datasets"]["Customer"]["state"], "partial")
        page = import_review.review(self.db, key, "customer.jsonl", "before shutdown")
        self.assertEqual(page["total"], 1)
        self.assertTrue(page["receipt"]["incompleteRecords"])
        self.assertEqual(meta["counts"]["Customer"], 1)

    def test_interruption_before_first_completed_dataset(self):
        original = b.Capture.preserve

        def save_one(*args, **kwargs):
            original(*args, **kwargs)
            raise InterruptedError

        with (
            patch.object(b.Capture, "preserve", save_one),
            self.assertRaises(InterruptedError),
        ):
            b.backup(self.db, "123", "sandbox", START, END, self.root / "none")
        key, meta = recovery.recover(self.db, recovery.pending(self.db)[0]["id"])
        self.assertEqual(meta["datasets"]["Account"]["state"], "partial")
        self.assertTrue(meta["incompleteRecords"])
        self.assertEqual(
            import_review.review(self.db, key, "account.jsonl")["total"],
            len(self.src.rows["Account"]),
        )
        portable.write_zip(self.db, key, io.BytesIO())

    def test_no_recovery_without_a_version(self):
        self.src.failed.add("invoice/10/pdf")
        self.src.versions["invoice/10"][1].pop("SyncToken")
        key, _ = b.backup(self.db, "123", "sandbox", START, END, self.root / "none")
        self.src.failed.clear()
        self.src.calls.clear()
        new, _ = recovery.retry_files(self.db, key, "123", self.root / "none")
        self.assertFalse(self.src.calls or self.src.detail)
        (failure,) = import_review.review(self.db, new)["receipt"]["documentErrors"]
        self.assertIn("No source version", failure["reason"])
