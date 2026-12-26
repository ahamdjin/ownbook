"""A project is preserved without turning a change order into a posting."""

from contextlib import closing
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import requests
import archive
from capture import verified_files
import import_review
import portable
import qbo_backup
import qbo_migration
import qbo_recovery
from preservation import projects
from preservation.test_additional import Company
from tests.test_qbo_backup import ENV, START, END, FILE, Source, response

KITCHEN = dict(
    id="39298034",
    name="Kitchen remodel",
    description="Walnut cabinet doors",
    customer={"id": "C"},
    parentProjectId="882",
    externalReferences=[dict(externalBlob={"ProjectRef": {"value": "999"}})],
)
OTHER = dict(id="882", name="Renovation", deleted=True)


def page(nodes, after=None):
    return response(
        dict(
            data={
                projects.LIST: dict(
                    edges=[{"node": node} for node in nodes],
                    pageInfo=dict(hasNextPage=after is not None, endCursor=after),
                )
            }
        )
    )


class ProjectSource(Company):
    def __init__(self):
        super().__init__()
        self.calls_gql = []
        self.pages = [page([OTHER], "cursor"), page([KITCHEN])]

    def projects(self, variables, basic):
        self.calls_gql.append((variables, basic))
        result = self.pages.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "test.sqlite")))
        self.source = ProjectSource()
        self.enterContext(patch.object(qbo_backup, "signed_file", return_value=FILE))

    def save(self):
        with patch.object(qbo_backup, "connection", return_value=self.source):
            return qbo_backup.backup(
                self.db, "123", "sandbox", START, END, self.root / "unused"
            )

    def restore(self, key):
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        db = self.enterContext(closing(archive.connect(self.root / "copy.sqlite")))
        portable.import_zip(db, stream, key)
        self.assertEqual(
            dict(verified_files(self.db, key)), dict(verified_files(db, key))
        )
        self.receipt = import_review.review(db, key)["receipt"]
        return db

    def test_list_and_project_links_after_restore(self):
        key, meta = self.save()
        self.assertEqual(
            self.source.calls_gql,
            [
                ({"first": 50, "after": None}, False),
                ({"first": 50, "after": "cursor"}, False),
            ],
        )
        self.assertEqual(meta["counts"]["Project"], 2)
        db = self.restore(key)
        entries = import_review.review(db, key, link_entries=True)
        self.assertIn(
            ("/ProjectRef", "39298034", "matched"),
            {(x["pointer"], x["target"]["id"], x["state"]) for x in entries},
        )
        self.assertFalse(any(x["target"]["id"] == "999" for x in entries))
        self.assertEqual(
            [c["name"] for c in self.receipt["categories"] if c["kind"] == "Project"],
            ["Kitchen remodel", "Renovation"],
        )
        raw = dict(verified_files(db, key))
        rows = list(map(json.loads, raw["project.jsonl"].splitlines()))
        self.assertEqual(rows[1]["data"], KITCHEN)
        self.assertEqual(raw[rows[1]["response"]], page([KITCHEN]).content)
        raw["project.jsonl"] = raw["project.jsonl"].replace(b"Walnut", b"Maple")
        with self.assertRaisesRegex(ValueError, "differ"):
            projects.verify(
                raw, meta, {p: v for p, v in raw.items() if p.endswith("-Project.json")}
            )

    def test_individual_lookup_and_wrong_id(self):
        for obj, count in [(KITCHEN, 2), (dict(id="999", name="Wrong project"), 1)]:
            self.source = ProjectSource()
            self.source.pages = [
                page([OTHER]),
                response(dict(data={projects.ONE: obj})),
            ]
            key, meta = self.save()
            self.assertEqual(self.source.calls_gql[-1], ({"id": "39298034"}, False))
            self.assertEqual(meta["counts"]["Project"], count)
            self.assertEqual(
                meta["datasets"]["Project"]["state"],
                "saved" if count == 2 else "partial",
            )
            import_review.review(self.db, key)

    def test_denied_preserves_references_and_financial_records(self):
        self.source.pages = [response({"errors": [{"message": "Insufficient scope"}]})]
        key, meta = self.save()
        self.assertEqual(meta["datasets"]["Project"]["state"], "unavailable")
        db = self.restore(key)
        self.assertIn(
            "Kitchen remodel", [c["name"] for c in self.receipt["categories"]]
        )
        self.assertTrue(
            any(
                x["target"]["id"] == "39298034" and x["state"] == "missing"
                for x in import_review.review(db, key, link_entries=True)
            )
        )
        self.assertTrue(meta["documents"]["saved"])

    def test_optional_endpoint_does_not_change_postings(self):
        self.source = Source()
        base = qbo_migration.convert(self.db, self.save()[0])[0]
        for result in (
            page([KITCHEN, OTHER]),
            response({"errors": [{"message": "forbidden"}]}),
            requests.Timeout("sensitive details"),
        ):
            self.source = Source()
            self.source.projects = lambda *_: result
            if isinstance(result, Exception):

                def fail(*_):
                    raise requests.Timeout("sensitive details")

                self.source.projects = fail
            key, meta = self.save()
            self.assertNotIn("sensitive details", json.dumps(meta))
            self.assertEqual(qbo_migration.convert(self.db, key)[0], base)

    def test_replay_interrupted_page_offline(self):
        self.source.pages = [page([KITCHEN], "next"), InterruptedError()]
        with self.assertRaises(InterruptedError):
            self.save()
        with patch.object(
            qbo_backup, "connection", side_effect=AssertionError("offline only")
        ):
            key, meta = qbo_recovery.recover(
                self.db, qbo_recovery.pending(self.db)[0]["id"]
            )
            self.assertTrue(meta["incompleteRecords"])
            self.assertEqual(meta["counts"]["Project"], 1)
            db = self.restore(key)
            self.assertEqual(
                import_review.review(db, key, "project.jsonl", "Walnut")["total"], 1
            )
            with self.assertRaisesRegex(ValueError, "Interrupted"):
                qbo_migration.convert(db, key)

    def test_repeated_cursor_partial_data_and_schema_fallback(self):
        err = response({"errors": [{"message": "Cannot query field projectNumber"}]})
        err.status_code = 400
        partial = page([KITCHEN], "next").json()
        partial["errors"] = [{"message": "Private field"}]
        self.source.pages = [err, page([OTHER], "next"), response(partial)]
        key, meta = self.save()
        self.assertEqual([v for _, v in self.source.calls_gql], [False, True, True])
        self.assertEqual(meta["counts"]["Project"], 2)
        self.assertEqual(meta["datasets"]["Project"]["state"], "partial")
        self.assertEqual(
            len(
                [
                    k
                    for k, v in verified_files(self.db, key)
                    if k.endswith("-Project.json")
                ]
            ),
            3,
        )
        self.restore(key)

    def test_no_request_when_company_could_not_be_confirmed(self):
        class Unconfirmed(ProjectSource):
            def __call__(self, path, params, accept="application/json"):
                if path.startswith("companyinfo/"):
                    raise requests.Timeout()
                return super().__call__(path, params, accept)

        self.source = Unconfirmed()
        key, meta = self.save()
        self.assertEqual(self.source.calls_gql, [])
        self.assertEqual(meta["datasets"]["Project"]["state"], "unavailable")
        self.restore(key)

    def test_missing_project_does_not_hide_remaining_projects(self):
        self.source.pages = [
            page([]),
            response({"errors": [{"message": "Not found"}]}),
            response({"data": {projects.ONE: KITCHEN}}),
        ]
        self.source.rows["Customer"][0]["ProjectRef"] = {"value": "12"}
        key, meta = self.save()
        self.assertEqual(
            [v.get("id") for v, _ in self.source.calls_gql], [None, "12", "39298034"]
        )
        self.assertEqual(meta["datasets"]["Project"]["state"], "partial")
        self.assertEqual(meta["counts"]["Project"], 1)
        self.restore(key)

    def test_connection_uses_read_only_query(self):
        with (
            patch.dict(os.environ, ENV),
            patch.object(qbo_backup, "QboRefreshTokenAuth") as auth,
            patch.object(requests, "post") as post,
        ):
            get = qbo_backup.connection("123", "sandbox", self.root / "unused")
            get.projects({"first": 50, "after": None}, False)
            args, kw = post.call_args
            self.assertEqual(args, ("https://qb-sandbox.api.intuit.com/graphql",))
            self.assertIs(kw["auth"], auth.return_value)
            self.assertFalse(kw["allow_redirects"])
            self.assertIn("projectManagementProjects(", kw["json"]["query"])
            self.assertNotIn("mutation", kw["json"]["query"])
