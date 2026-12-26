"""Separate companies, multiple captures and safe repeat imports."""

from pathlib import Path
import json
import os
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch

from company_sources import WorkspaceIndex, identity
from tests.test_qbo_backup import END, START, ENV, FILE, Source, api, b, crm, server


class CompanyImports(unittest.TestCase):
    def test_ten_companies_and_legacy_book(self):
        def code(realm, environment="sandbox"):
            return identity(None, {"qbo": dict(realm=realm, environment=environment)})

        books = [
            dict(id=str(n), name="Workspace " + str(n), _snapshot="old" + str(n))
            for n in range(10)
        ]
        candidates = {
            f"{version}{n}": (
                None,
                version + str(n),
                None,
                dict(_company_key=code(str(n))),
            )
            for n in range(10)
            for version in ("old", "new")
        }
        index = WorkspaceIndex(books, candidates)
        for n in range(10):
            self.assertEqual([x["id"] for x in index.matches("new" + str(n))], [str(n)])
            self.assertTrue(index.matches("old" + str(n))[0]["exact"])
        self.assertNotEqual(code("12"), code("12", "production"))
        self.assertFalse(index.matches(None))

    def test_api_two_captures_and_copy(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        src = Source()
        self.enterContext(patch.dict(os.environ, ENV))
        self.enterContext(patch.object(b, "connection", return_value=src))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(crm, "KEY", root / "offline"))
        setup = api.issue(root, "setup", "provision")

        def call(route, body=None):
            return server.http(port, setup, route, body)

        def capture():
            key = call("/imports/backup", {"from": START, "through": END})["id"]
            call("/imports/verify/" + key, {})
            return next(x for x in call("/imports/catalog") if x["id"] == key)

        with server.serve(root) as port:
            with patch.dict(os.environ, QBO_REALM_ID="12223334444"):
                self.assertEqual(
                    call("/imports/connection"),
                    dict(ready=True, companyHint="4444", environment="sandbox"),
                )
            with self.assertRaisesRegex(ValueError, "verified backup"):
                call("/books", dict(source=[], name="Invalid"))
            first = capture()
            self.assertFalse(first["workspaces"])
            original = call("/books", dict(source=first["source"], name="Original"))[
                "id"
            ]
            src.rows["Customer"].append(dict(Id="Extra", DisplayName="New customer"))
            second = capture()
            self.assertNotEqual(first["source"], second["source"])
            self.assertEqual(
                second["workspaces"], [dict(id=original, name="Original", exact=False)]
            )
            for item in (first, second):
                with self.assertRaisesRegex(ValueError, "already has a workspace"):
                    call("/books", dict(source=item["source"], name="Unintended"))
            with self.assertRaisesRegex(ValueError, "selected company"):
                call(
                    "/books", dict(source=second["source"], name="Bad", copyOf="wrong")
                )
            self.assertEqual(len(call("/books")["books"]), 1)
            copy = call(
                "/books", dict(source=second["source"], name="Copy", copyOf=original)
            )["id"]
            self.assertNotEqual(original, copy)
        with server.serve(root) as port:
            result = call("/books")
            self.assertNotIn("_binding", json.dumps(result))
            self.assertNotIn("_company_key", json.dumps(result))
            for item in result["sources"]:
                self.assertEqual(len(item["workspaces"]), 2)
                self.assertTrue(item["workspaces"][0]["exact"])
                self.assertFalse(item["workspaces"][1]["exact"])
            for key, count in [(original, 4), (copy, 5)]:
                auth = api.issue(root, key, "read")
                state = server.http(port, auth, "/books/" + key)
                self.assertEqual(len(state["contacts"]), count)
                self.assertEqual(len(state["acts"]), 5)
        with closing(sqlite3.connect(root / (original + ".sqlite"))) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM import_binding").fetchone()[0], 1
            )

    def test_ten_same_named_companies_after_restart(self):
        class Fixture(Source):
            def __call__(self, path, *args, **kwargs):
                if path == "companyinfo/" + os.environ["QBO_REALM_ID"]:
                    path = "companyinfo/123"
                return super().__call__(path, *args, **kwargs)

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        src = Fixture()
        self.enterContext(patch.dict(os.environ, ENV))
        self.enterContext(patch.object(b, "connection", return_value=src))
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.enterContext(patch.object(crm, "KEY", root / "offline"))
        setup = api.issue(root, "setup", "provision")

        def call(route, body=None):
            return server.http(port, setup, route, body)

        expected = {}
        with server.serve(root) as port:
            for i in range(10):
                os.environ["QBO_REALM_ID"] = str(200 + i)
                key = call("/imports/backup", {"from": START, "through": END})["id"]
                call("/imports/verify/" + key, {})
                item = next(x for x in call("/imports/catalog") if x["id"] == key)
                self.assertFalse(item["workspaces"])
                name = f"Business {i}"
                uid = call("/books", dict(source=item["source"], name=name))["id"]
                expected[item["source"]] = dict(id=uid, name=name, exact=True)

        with server.serve(root) as port:
            result = call("/books")
            self.assertEqual(len(set(x["id"] for x in result["books"])), 10)
            self.assertEqual(len(result["sources"]), 10)
            for item in result["sources"]:
                self.assertEqual(item["workspaces"], [expected[item["id"]]])
