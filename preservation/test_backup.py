"""One offline company from capture to reopened archive, with no posting required."""

import io
import json
import posixpath
import re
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
from preservation.fields import INCLUDE
from tests.test_qbo_backup import ENV, FILE, START, END, Source, response, api, server
from tests.test_qbo_reads import failure


class CustomCompany(Source):
    def __init__(self):
        super().__init__()
        self.queries = []
        self.rows["Invoice"][0]["CustomField"] = [
            dict(DefinitionId="1", Name="Crew #", StringValue="00043"),
            dict(DefinitionId="2", Name="Ready", BooleanValue=False),
            dict(DefinitionId="3", Name="Count", NumberValue=0),
            dict(DefinitionId="4", Name="Comment", StringValue=""),
            dict(DefinitionId="5", Name="Unknown", FutureValue={"key": "future"}),
        ]
        self.rows["Invoice"][1]["CustomField"] = [
            dict(DefinitionId="1", Name="Previous name", StringValue="A01")
        ]
        self.rows["Invoice"][0]["Line"][0]["CustomField"] = [
            dict(DefinitionId="1", Name="Crew #", StringValue="Line field")
        ]
        self.rows["Bill"][0]["CustomField"] = [
            dict(DefinitionId="1", Name="Crew #", StringValue="Other crew")
        ]
        self.rows["Customer"][0]["CustomField"] = [
            dict(DefinitionId="1", Name="Crew #", StringValue="Customer value")
        ]
        self.rows["Estimate"][0]["CustomField"] = [
            dict(DefinitionId="1", StringValue="No label")
        ]
        self.rows["TimeActivity"] = [
            dict(Id="702", CustomField=[dict(StringValue="<script>bad()</script>")])
        ]
        self.rows["Vendor"] += [
            dict(Id="extra" + str(n), DisplayName="Supplier " + str(n))
            for n in range(201)
        ]

    def __call__(self, path, params, accept="application/json"):
        if path == "preferences":
            return response(
                {
                    "Preferences": {
                        "SalesFormsPrefs": {
                            "CustomField": [
                                {
                                    "CustomField": [
                                        dict(
                                            Name="SalesFormsPrefs.SalesCustomName1",
                                            StringValue="Crew #",
                                        ),
                                        dict(
                                            Name="SalesFormsPrefs.SalesCustomName9",
                                            StringValue="Unused field",
                                        ),
                                        dict(
                                            Name="SalesFormsPrefs.UseSalesCustom1",
                                            BooleanValue=True,
                                        ),
                                    ]
                                }
                            ]
                        }
                    }
                }
            )
        if path == "query":
            self.queries.append(params)
            if "FROM Customer " in params["query"] and "include" in params:
                raise failure(403)
        return super().__call__(path, params, accept)


def sample(root, src):
    with (
        patch.dict("os.environ", ENV),
        patch.object(b, "connection", return_value=src),
        patch.object(b, "signed_file", return_value=FILE),
        closing(archive.connect(root / "archive.sqlite")) as db,
    ):
        key, meta = b.backup(db, "123", "sandbox", START, END, root / "unused")
        out = io.BytesIO()
        portable.write_zip(db, key, out)
        return key, meta, out.getvalue()


class Preservation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = CustomCompany()
        self.key, self.meta, self.blob = sample(self.root, self.src)
        self.zip = self.enterContext(zipfile.ZipFile(io.BytesIO(self.blob)))

    def test_standalone_zip_and_links(self):
        contents = set(self.zip.namelist())
        self.assertIn("Start here.html", contents)
        self.assertIn("Browse/Contacts/vendor-2.html", contents)
        self.assertIn("Browse/Reports/trial_balance-1.html", contents)
        for path in contents:
            if not path.endswith(".html"):
                continue
            html = self.zip.read(path).decode()
            self.assertNotIn("<script", html)
            for link in re.findall(r'href="([^"]*)"', html):
                name = posixpath.normpath(
                    posixpath.join(posixpath.dirname(path), link.split("#")[0])
                )
                self.assertIn(name, contents, (path, link))
                if "#" in link:
                    self.assertIn(
                        'id="' + link.split("#")[1] + '"', self.zip.read(name).decode()
                    )
        self.assertIn(
            b"&lt;script&gt;", self.zip.read("Browse/Custom fields/index.html")
        )

    def test_every_field_entry_and_inactive_setting(self):
        directory = json.loads(self.zip.read("Browse/Custom fields/definitions.json"))
        entries = list(
            map(
                json.loads,
                self.zip.read("Browse/Custom fields/values.jsonl").splitlines(),
            )
        )
        self.assertEqual(
            (directory["occurrences"], directory["values"], directory["unidentified"]),
            (11, 10, 1),
        )
        sales = next(
            g
            for g in directory["definitions"]
            if g["scope"] == "sales" and g["definitionId"] == "1"
        )
        self.assertEqual(set(sales["names"]), {"Crew #", "Previous name"})
        self.assertEqual(sales["values"], 3)
        self.assertEqual(
            len({e["field"] for e in entries if e["raw"].get("Name") == "Crew #"}), 4
        )
        self.assertTrue(
            any(
                f["label"] == "Unused field" and not f["occurrences"]
                for f in directory["definitions"]
            )
        )
        for entry in entries:
            src = json.loads(
                self.zip.read("capture/" + entry["file"]).splitlines()[
                    entry["record"] - 1
                ]
            )
            for part in entry["pointer"][1:].split("/"):
                src = src[int(part)] if isinstance(src, list) else src[part]
            self.assertEqual(src, entry["raw"])
        self.assertIn("00043", [e["values"].get("StringValue") for e in entries])

    def test_fallback_preserves_filter_and_gaps(self):
        calls = [q for q in self.src.queries if "FROM Customer " in q["query"]]
        self.assertEqual(calls[0]["include"], INCLUDE)
        self.assertEqual(calls[1], {"query": calls[0]["query"]})
        self.assertIn("Active IN (true, false)", calls[1]["query"])
        self.assertEqual(self.meta["counts"]["Customer"], 3)
        fields = json.loads(self.zip.read("receipt.json"))["customFields"]
        self.assertEqual(fields["fallback"], ["Customers"])
        self.assertEqual(
            self.meta["datasets"]["Invoice"]["fieldRead"], "expandedRequested"
        )

    def test_restore_duplicate_reexport_and_api_without_book(self):
        folder = self.root / "empty"
        (folder / "imports").mkdir(parents=True)
        with closing(archive.connect(folder / "imports/archive.sqlite")) as db:
            for _ in range(2):
                self.assertEqual(
                    portable.import_zip(db, io.BytesIO(self.blob), self.key), self.key
                )
            self.assertEqual(len(import_review.captures(db)), 1)
            self.assertIsNone(import_review.checked_receipt(db, self.key))
            original = {
                k.removeprefix("capture/"): self.zip.read(k)
                for k in self.zip.namelist()
                if k.startswith("capture/")
            }
            self.assertEqual(dict(b.c.verified_files(db, self.key)), original)
        with server.serve(folder) as port:
            from urllib.request import urlopen

            with urlopen(f"http://127.0.0.1:{port}/backups") as result:
                self.assertEqual(result.status, 200)
            token = api.issue(folder, "setup", "provision")
            cat = server.http(port, token, "/imports/catalog")[0]
            self.assertFalse(cat["source"])
            entries = server.http(port, token, "/imports/fields/" + cat["id"])
            self.assertEqual(len(entries), 11)
            data = server.http(port, token, "/imports/download/" + cat["id"])
            with zipfile.ZipFile(io.BytesIO(data)) as exported:
                self.assertEqual(
                    {k: exported.read(k) for k in exported.namelist()},
                    {k: self.zip.read(k) for k in self.zip.namelist()},
                )
        self.assertFalse(list(folder.glob("*.sqlite")))

    def test_failed_preview_cannot_block_rescue_or_bypass_integrity(self):
        with (
            closing(archive.connect(self.root / "archive.sqlite")) as db,
            patch.object(
                import_review, "review", side_effect=ValueError("unknown schema")
            ),
        ):
            out = io.BytesIO()
            portable.write_zip(db, self.key, out)
            with zipfile.ZipFile(out) as z:
                self.assertTrue(json.loads(z.read("receipt.json"))["originalsOnly"])
                for path in self.zip.namelist():
                    if path.startswith("capture/"):
                        self.assertEqual(z.read(path), self.zip.read(path))
            with db:
                db.execute(
                    "UPDATE artifacts SET payload=? WHERE capture=? AND file='customer.jsonl'",
                    (b"changed", self.key),
                )
            self.assertRaisesRegex(
                ValueError,
                "Damaged artifact",
                portable.write_zip,
                db,
                self.key,
                io.BytesIO(),
            )

    def test_restore_never_uses_browse_pages(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as bundle:
            for name in self.zip.namelist():
                bundle.writestr(
                    name,
                    b"false values"
                    if name.endswith("/values.jsonl")
                    else self.zip.read(name),
                )
        with closing(archive.connect(self.root / "new.sqlite")) as db:
            portable.import_zip(db, out, self.key)
            self.assertEqual(
                len(import_review.review(db, self.key, field_entries=True)), 11
            )
            with zipfile.ZipFile(out, "a") as bundle:
                bundle.writestr("Browse/../extra.html", b"unexpected")
            self.assertRaisesRegex(
                ValueError, "inventory", portable.import_zip, db, out, self.key
            )
