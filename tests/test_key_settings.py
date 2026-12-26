"""Local settings grant lifecycle with disposable books and a loopback server."""

from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import crm
import operations
from tests.test_accounting_api import test_server as server


class KeySettings(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(crm, "KEY", self.root / "offline.key"))
        self.book = operations.initialize(self.root, "Temporary")
        self.other = operations.initialize(self.root, "Other")
        self.port = self.enterContext(server.serve(self.root))
        self.origin = f"http://127.0.0.1:{self.port}"

    def call(self, body, book=None, status=200, origin=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(
                "POST",
                "/api/books/" + (book or self.book) + "/access-keys",
                json.dumps(body),
                {
                    "origin": origin or self.origin,
                    "x-ledger": "local",
                    "content-type": "application/json",
                },
            )
            result = conn.getresponse()
            self.assertEqual(result.status, status)
            if status == 200:
                self.assertEqual(result.getheader("Cache-Control"), "no-store")
            return json.load(result)
        finally:
            conn.close()

    def test_issue_and_revoke(self):
        request = dict(action="create", name="Temporary key", scope="read", days=1)
        self.call(request, origin="https://example.org", status=403)
        created = self.call(request)
        token = created["token"]
        listed = self.call(dict(action="list"))
        self.assertNotIn(token, json.dumps(listed))
        self.assertEqual(listed["keys"], created["keys"])
        self.assertEqual(self.call(dict(action="list"), self.other)["keys"], [])
        ref = listed["keys"][0]["id"]
        self.call(request, status=400)
        self.call(dict(action="revoke", id=ref), self.other, status=400)
        path = "/books/" + self.book
        server.http(self.port, token, path, status=200)
        server.http(self.port, token, "/books/" + self.other, status=403)
        server.http(self.port, token, path + "/actions", {}, 403)
        server.http(self.port, token, path + "/access-keys", request, 403)
        for f in (self.root / ".api-keys").iterdir():
            self.assertNotIn(token, f.read_text())
        self.assertEqual(self.call(dict(action="revoke", id=ref))["keys"], [])
        server.http(self.port, token, path, status=401)

    def test_invalid_requests_and_no_api_escalation(self):
        for field, value in (
            ("scope", "provision"),
            ("days", 0),
            ("days", 366),
            ("name", " "),
            ("days", True),
        ):
            request = dict(action="create", name="Example", scope="read", days=7)
            request[field] = value
            self.call(request, status=400)
        for scope in ("write", "delivery"):
            request = dict(action="create", name=scope, scope=scope, days=30)
            token = self.call(request)["token"]
            server.http(
                self.port,
                token,
                "/books/" + self.book + "/access-keys",
                request,
                403,
            )
