"""HTTP contracts and workspace boundaries. No real keys, network providers or user books."""

import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import api_suite as test_server

import accounting_api as api
import crm
from tests.sample_book import initialize_sample
import operations


class IntegrationAPI(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(crm, "KEY", self.folder / "offline.key"))
        demo = test_server.ROOT / "data/qbo-demo"
        self.book = initialize_sample(self.folder, "Demo")
        self.path = "/books/" + self.book
        self.writer = api.issue(self.folder, self.book, "write")
        self.reader = api.issue(self.folder, self.book)
        self.delivery = api.issue(self.folder, self.book, "delivery")
        self.setup = api.issue(self.folder, "setup", "provision")
        self.port = self.enterContext(
            test_server.serve(self.folder, [(demo / "archive.sqlite", None)])
        )

    def test_failed_workspace_setup_never_posts_a_book(self):
        folder = self.folder / "isolated" / "workspaces"
        first = operations.initialize(folder, "First")
        token = api.issue(folder, "setup", "provision")
        with (
            test_server.serve(folder, integrated=True) as port,
            patch.object(test_server.app, "initialize", wraps=operations.initialize) as create,
            patch.object(test_server.app.workspace.Registry, "provision",
                         side_effect=ValueError("Workspace setup failed")),
        ):
            test_server.http(port, token, "/books", {"name": "Second"}, 400)
            create.assert_not_called()
            self.assertEqual(list(folder.glob("*.sqlite")), [folder / (first + ".sqlite")])

    def test_existing_workspace_loads_during_provisioning(self):
        from concurrent.futures import ThreadPoolExecutor
        from http.client import HTTPConnection
        from threading import Event

        entered, release = Event(), Event()
        initialize = test_server.app.initialize

        def paused(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(15))
            return initialize(*args, **kwargs)

        with patch.object(test_server.app, "initialize", paused), ThreadPoolExecutor(1) as executor:
            creating = executor.submit(self.send, self.setup, "/books", {"name": "Next"})
            try:
                self.assertTrue(entered.wait(5))
                for url in ("/twenty/migration", "/twenty/overview", "/"):
                    conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
                    try:
                        conn.request("GET", url)
                        response = conn.getresponse()
                        self.assertEqual(response.status, 200)
                        response.read()
                    finally:
                        conn.close()
                self.assertFalse(creating.done())
            finally:
                release.set()
            self.assertNotEqual(creating.result()["id"], self.book)

    def send(self, secret, route, body=None, status=200, **extra):
        return test_server.http(self.port, secret, route, body, status, extra)

    def test_main_book_can_save_while_another_tab_creates_a_workspace(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        folder = self.folder / "concurrent" / "workspaces"
        primary = operations.initialize(folder, "Primary")
        setup = api.issue(folder, "setup", "provision")
        writer = api.issue(folder, primary, "write")
        entered, release = Event(), Event()

        def hold_setup(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(10))
            raise ValueError("Stop before launching the synthetic workspace")

        with (
            patch.object(test_server.app.workspace.Registry, "provision", side_effect=hold_setup),
            patch.object(test_server.app.ledger_views, "sync") as sync,
            test_server.serve(folder, integrated=True) as port,
            ThreadPoolExecutor(1) as pool,
        ):
            creating = pool.submit(test_server.http, port, setup, "/books", {"name": "Next"}, 400)
            try:
                self.assertTrue(entered.wait(5))
                test_server.http(port, writer, "/books/" + primary + "/actions", {
                    "op": "company", "name": "Primary updated", "version": 0, "request": "rename-main",
                }, 200)
                sync.assert_called_once_with(folder / (primary + ".sqlite"))
                self.assertFalse(creating.done())
            finally:
                release.set()
            creating.result()
            state = test_server.http(port, writer, "/books/" + primary)
            self.assertEqual(state["company"]["name"], "Primary updated")

    def test_native_sync_protects_the_saving_secondary_from_suspension(self):
        from concurrent.futures import ThreadPoolExecutor
        from http.client import HTTPConnection
        from threading import Event
        import json

        folder = self.folder / "integrated" / "workspaces"
        folder.mkdir(parents=True)
        primary = operations.initialize(folder, "Private")
        started, release = Event(), Event()

        def syncing(path):
            self.assertEqual(path.stem, key)
            started.set()
            self.assertTrue(release.wait(10))
            return True

        def browser(route):
            conn = HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("POST", "/api/books" + route, '{"name":"Next"}', {
                    "Content-Type": "application/json", "X-Ledger": "local",
                    "Origin": f"http://127.0.0.1:{port}",
                })
                res = conn.getresponse()
                return res.status, json.loads(res.read())
            finally:
                conn.close()

        with (
            patch.object(test_server.app.ledger_views, "sync", syncing),
            patch.object(test_server.app.workspace.Registry, "provision") as provision,
            test_server.serve(folder, integrated=True) as port,
            ThreadPoolExecutor(1) as pool,
        ):
            key = operations.initialize(folder, "Second")
            other = operations.initialize(folder, "Third")
            for book_id in (key, other):
                business = test_server.app.workspace.Business.new(folder.parent / "businesses" / book_id)
                (business.root / "ready").write_text(book_id)
            writer = api.issue(folder, key, "write")
            job = pool.submit(test_server.http, port, writer, "/books/" + key + "/actions",
                              {"op": "syncViews"})
            try:
                self.assertTrue(started.wait(5))
                status, result = browser("/" + primary + "/open")
                self.assertEqual(status, 200)
                self.assertEqual(len(result["ticket"]), 64)
                self.assertFalse(job.done())
                for route in ("/" + other + "/open", ""):
                    status, result = browser(route)
                    self.assertEqual(status, 400)
                    self.assertIn("saving", result["error"])
                provision.assert_not_called()
            finally:
                release.set()
            self.assertTrue(job.result()["changed"])
            status, result = browser("/" + primary + "/open")
            self.assertEqual(status, 200)
            self.assertEqual(len(result["ticket"]), 64)

    def test_catalog_and_linked_records(self):
        before = self.send(self.reader, self.path)
        body = dict(op="importProducts", body="Product,Rate,Income account\nRepair,80,Service revenue")
        review = self.send(self.reader, self.path + "/preview", body)
        self.assertFalse(review["errors"])
        self.assertEqual(review["count"], 1)
        command = dict(body, mapping=review["mapping"], request="catalog-1", version=before["company"]["version"])
        self.send(self.reader, self.path + "/actions", command, 403)
        saved = self.send(self.writer, self.path + "/actions", command)
        self.assertEqual(len(saved["id"]), 1)
        self.assertEqual(saved, self.send(self.writer, self.path + "/actions", command))
        after = self.send(self.reader, self.path)
        self.assertEqual(before["acts"], after["acts"])
        self.assertTrue(any(x["name"] == "Repair" for x in after["products"]))
        by_id = {x["id"]: x for x in after["acts"]}
        receipt = next(x for x in after["acts"] if x["kind"] == "Receipt" and x["links"])
        invoice = by_id[receipt["links"][0]["id"]]
        self.assertIn(invoice["id"], receipt["connections"]["entries"])
        self.assertIn(receipt["id"], invoice["connections"]["entries"])

    def test_key_scopes(self):
        self.send(None, self.path, status=401)
        self.send("x" * 48, self.path, status=401)
        self.send(self.reader, self.path + "/actions", {}, 403)
        self.send(self.delivery, self.path + "/invoices", {}, 403)
        self.send(self.writer, self.path + "/delivery", {}, 403)
        self.send(self.reader, self.path, status=403, Origin="http://localhost")
        self.send(self.reader, "/books", status=403)
        self.send(self.writer, "/imports/catalog", status=403)
        self.send(self.setup, self.path, status=403)
        self.send(
            self.writer,
            self.path + "/actions",
            {},
            415,
            **{"Content-Type": "text/plain"},
        )
        other = self.send(self.setup, "/books", {"name": "Separate"})["id"]
        self.send(self.writer, "/books/" + other, status=403)
        self.send(self.writer, "/books/" + other + "/actions", {}, 403)
        other_key = api.issue(self.folder, other)
        self.assertEqual(
            self.send(other_key, "/books/" + other + "/transactions")["total"], 0
        )
        with patch.object(api.time, "time", return_value=9999999999):
            self.send(self.reader, self.path, status=401)

    def test_collections_and_reports(self):
        schema = self.send(self.reader, "/openapi.json")
        self.assertEqual(schema["security"], [{"localKey": []}])
        snapshot = self.send(self.reader, self.path)
        for resource in self.send(self.reader, self.path + "/resources")["collections"]:
            with self.subTest(resource=resource):
                rows = self.send(self.reader, self.path + "/" + resource + "?limit=1")
                expected = (
                    snapshot[api.COLLECTIONS[resource]]
                    if resource in api.COLLECTIONS
                    else [
                        a
                        for a in snapshot["acts"]
                        if a["kind"] == api.RESOURCES[resource]
                    ]
                )
                self.assertEqual(rows["total"], len(expected))
                self.assertEqual(rows["data"], expected[:1])
                if expected and "id" in expected[0]:
                    item = self.send(
                        self.reader,
                        self.path + "/" + resource + "/" + str(expected[0]["id"]),
                    )
                    self.assertEqual(item["data"], expected[0])
        self.assertEqual(
            self.send(self.reader, self.path + "/transactions?offset=1&limit=1")[
                "data"
            ],
            snapshot["acts"][1:2],
        )
        self.send(self.reader, self.path + "/invoices/999999", status=404)
        self.send(self.reader, self.path + "/invoices?limit=0", status=422)
        self.assertEqual(
            self.send(self.reader, self.path + "/reports"), snapshot["reports"]
        )
        self.assertEqual(
            self.send(self.reader, self.path + "/check")["entries"],
            len(snapshot["acts"]),
        )

    def test_retries_and_invalid_input(self):
        current = self.send(self.reader, self.path)
        body = {
            "request": "retry",
            "version": current["company"]["version"],
            "kind": "Invoice",
            "description": "Draft",
        }
        first = self.send(self.writer, self.path + "/drafts", body)
        self.assertEqual(self.send(self.writer, self.path + "/drafts", body), first)
        self.send(self.writer, self.path + "/drafts", dict(body, request="stale"), 400)
        self.send(
            self.writer, self.path + "/drafts", dict(body, description="Changed"), 400
        )
        self.send(self.writer, self.path + "/actions", dict(body, op="remove"), 422)
        self.send(self.writer, self.path + "/invoices", {}, 422)
        self.send(self.writer, self.path + "/bills", body, 422)
        self.assertEqual(self.send(self.reader, self.path + "/drafts")["total"], 1)
        self.assertEqual(
            self.send(self.reader, self.path + "/transactions")["total"],
            len(current["acts"]),
        )

    def test_budget_compound_identifier(self):
        book = self.send(self.reader, self.path)
        account = next(r["id"] for r in book["accounts"] if r["name"] == "Rent")
        self.send(
            self.writer,
            self.path + "/actions",
            {
                "op": "budget",
                "month": "2026-11",
                "amounts": {str(account): "351.15"},
                "request": "budget",
                "version": book["company"]["version"],
            },
        )
        self.assertEqual(
            self.send(self.reader, self.path + "/budgets/2026-11:" + str(account))[
                "data"
            ]["amount"],
            35115,
        )

    def test_previews(self):
        current = self.send(self.reader, self.path)
        bank = next(a["id"] for a in current["accounts"] if a["role"] == "BANK")
        url = self.path + "/preview"
        loan = self.send(
            self.reader,
            url,
            {
                "op": "loan",
                "day": "2023-01-01",
                "first": "2023-01-31",
                "months": 12,
                "principal": "1000",
                "rate": "6",
                "bank": bank,
            },
        )
        self.assertEqual(len(loan), 12)
        rows = self.send(
            self.reader,
            url,
            {
                "body": "Date,Description,Amount\n"
                + current["today"]
                + ",Deposit,12.34",
                "format": "ISO",
                "bank": bank,
            },
        )
        self.assertEqual(rows[0]["amount"], 1234)
        quote = self.send(
            self.reader,
            url,
            {
                "op": "invoiceQuote",
                "currency": "USD",
                "invoice": {},
                "items": [{"qty": "3", "rate": "11.50"}],
            },
        )
        self.assertEqual(quote["total"], 3450)
        self.assertEqual(
            self.send(self.reader, self.path)["company"], current["company"]
        )

    def test_qbo_import_api(self):
        if not (test_server.ROOT / "data/qbo-demo/archive.sqlite").is_file():
            self.skipTest("Generate the synthetic QBO example first")
        candidates = self.send(self.setup, "/imports/catalog")
        capture = next(r for r in candidates if r["source"] and r["demo"])
        self.assertTrue(self.send(self.setup, "/imports/review/" + capture["id"]))
        books = self.send(self.setup, "/books")
        self.assertIn(capture["source"], [r["id"] for r in books["sources"]])
        key = self.send(
            self.setup, "/books", {"name": "QA Migration", "source": capture["source"]}
        )["id"]
        token = api.issue(self.folder, key)
        self.assertEqual(
            self.send(token, "/books/" + key + "/check")["entries"], capture["count"]
        )
