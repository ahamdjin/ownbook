"""Provider-specific categories in isolated synthetic archives."""

import io
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import connectors
import import_review
import operations
import portable
import qbo_backup
import qbo_migration
from tests.test_qbo_backup import END, ENV, FILE, api, crm, response, server
from tests.test_qbo_history import FROM, History


def xero_fixture(db, root, title="Lake Studio"):
    root.mkdir()
    (root / "tenant.json").write_text(
        json.dumps(dict(tenantName=title, tenantId="fixture"))
    )
    for path, records in {
        "accounts": [
            dict(Name="Photo equipment", AccountID="abc", Code="043", Type="FIXED")
        ],
        "trackingcategories": [
            dict(
                Name="Territory",
                TrackingCategoryID="x",
                Options=[
                    dict(Name="North", TrackingOptionID="d", Status="ACTIVE"),
                    dict(Name="East", TrackingOptionID="z", Status="ARCHIVED"),
                ],
            )
        ],
        "invoices": [
            dict(
                InvoiceNumber="A-2",
                LineItems=[
                    dict(
                        Tracking=[
                            dict(
                                TrackingCategoryID="x",
                                TrackingOptionID="d",
                                Name="Territory",
                                Option="North",
                            )
                        ]
                    )
                ],
            )
        ],
        "NewCategories": [dict(Name="Printed media", CategoryID="x1")],
    }.items():
        (root / (path + ".jsonl")).write_text(
            "".join(json.dumps(r) + "\n" for r in records)
        )
    return connectors.store(db, connectors.XERO, root)


def qbo_fixture(db, root):
    source = History()
    source.rows["Class"] = [
        dict(
            Id="7",
            Name="West",
            FullyQualifiedName="Retail:West",
            ParentRef=dict(value="8"),
        ),
        dict(Id="8", Name="Retail"),
        dict(Id="9", Name="West", FullyQualifiedName="Online:West", Active=False),
    ]
    source.rows["Department"] = [dict(Id="7", Name="Denver")]
    source.rows["Account"].append(
        dict(Id="70", Name="Special levy", AccountType="FutureType")
    )
    source.rows["Invoice"][0]["DepartmentRef"] = {"value": "7"}
    source.rows["Invoice"][0]["Line"][0]["SalesItemLineDetail"]["ClassRef"] = {
        "value": "7"
    }
    source.rows["Invoice"][1]["ClassRef"] = {"value": "404", "name": "Closed branch"}

    def get(path, params, accept="application/json"):
        r = source(path, params, accept)
        if path == "query" and params["query"].startswith("SELECT * FROM Class "):
            data = r.json()
            data["QueryResponse"]["ProjectPhases"] = [dict(Id="9", Name="Walkthrough")]
            data["QueryResponse"]["ProjectCategories"] = [
                dict(Id="19", Name="Grant funding")
            ]
            return response(data)
        return r

    with (
        patch.dict("os.environ", ENV),
        patch.object(qbo_backup, "connection", return_value=get),
        patch.object(qbo_backup, "signed_file", return_value=FILE),
    ):
        return qbo_backup.backup(db, "123", "sandbox", FROM, END, root / "unused")[0]


class CompanyCategories(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "first.sqlite"))
        )
        self.enterContext(patch.object(crm, "KEY", self.root / "offline.key"))

    def test_xero_isolation_and_zip(self):
        key = xero_fixture(self.db, self.root / "tenant")
        qbo = qbo_fixture(self.db, self.root)
        info = import_review.review(self.db, key)["receipt"]
        self.assertEqual(info["provider"], "Xero")
        self.assertFalse(info["missing"])
        groups = {row["name"]: row for row in info["categories"]}
        self.assertEqual(groups["North"]["references"], 1)
        self.assertEqual(groups["East"]["status"], "Inactive")
        self.assertEqual(groups["North"]["group"], "Territory")
        self.assertEqual(groups["Photo equipment"]["code"], "043")
        self.assertIn("Printed media", groups)
        self.assertNotIn("Denver", groups)
        self.assertNotIn(
            "Territory",
            str(import_review.review(self.db, qbo)["receipt"]["categories"]),
        )
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        second = self.enterContext(
            closing(archive.connect(self.root / "second.sqlite"))
        )
        with self.assertRaisesRegex(ValueError, "Wrong or damaged"):
            portable.import_zip(second, stream, qbo)
        self.assertEqual(portable.import_zip(second, stream, key), key)
        self.assertEqual(info, import_review.review(second, key)["receipt"])
        with server.serve(
            self.root / "books", [(self.root / "first.sqlite", None)]
        ) as port:
            setup = api.issue(self.root / "books", "setup", "provision")
            catalog = server.http(port, setup, "/imports/catalog")
            row = next(r for r in catalog if r["provider"] == "Xero")
            self.assertEqual(row["name"], "Lake Studio")
            self.assertFalse(row["canVerify"])
            self.assertTrue(
                server.http(port, setup, "/imports/download/" + row["id"]).startswith(
                    b"PK"
                )
            )
            self.assertEqual(
                server.http(port, setup, "/imports/review/" + row["id"])["receipt"],
                info,
            )

    def test_details_and_unknowns(self):
        key = qbo_fixture(self.db, self.root)
        info = import_review.review(self.db, key)["receipt"]
        groups = {r["name"]: r for r in info["categories"]}
        self.assertEqual(groups["Walkthrough"]["group"], "Project phases")
        self.assertEqual(groups["Retail:West"]["parentName"], "Retail")
        self.assertEqual(groups["Grant funding"]["group"], "Project categories")
        self.assertEqual(groups["Denver"]["id"], groups["Retail:West"]["id"])
        self.assertEqual(groups["Online:West"]["status"], "Inactive")
        self.assertEqual(groups["Closed branch"]["status"], "Reference only")
        self.assertEqual(groups["Special levy"]["status"], "Review account type")
        self.assertEqual(groups["Retail:West"]["references"], 1)
        row = groups["Retail:West"]
        result = import_review.review(self.db, key, row["file"], record=row["record"])
        self.assertEqual(
            [json.loads(r)["FullyQualifiedName"] for r in result["rows"]],
            ["Retail:West"],
        )
        with self.assertRaisesRegex(ValueError, "Invalid source record"):
            import_review.review(self.db, key, row["file"], record=9999)
        journal, control = qbo_migration.convert(self.db, key)
        snap = archive.ingest(self.db, "journal-v1", journal, control)
        book = operations.initialize(
            self.root,
            "Categories",
            source=(self.db, snap, json.loads(control)["qbo"]["roles"]),
        )
        state = operations.snapshot(self.root / (book + ".sqlite"))
        doc = next(a for a in state["acts"] if a["num"] == "10")
        cats = {r["name"]: r for r in doc["detail"]["sourceCategories"]}
        self.assertEqual(cats["Retail:West"]["line"], 1)
        self.assertIsNone(cats["Denver"]["line"])
        self.assertNotIn("Special levy", [a["name"] for a in state["accounts"]])

    def test_reference_ids_belong_to_their_own_parent(self):
        from source_categories import directory, transaction_categories

        groups = [
            dict(
                Name=title,
                TrackingCategoryID=idx,
                Options=[dict(Name="West", TrackingOptionID="same")],
            )
            for title, idx in (("Sales region", "A"), ("Delivery region", "B"))
        ]
        files = {
            "trackingcategories.jsonl": b"\n".join(
                json.dumps(x).encode() for x in groups
            ),
            "items.jsonl": b'{"Name":"Ink","ItemID":"x","Code":"007"}',
            "invoices.jsonl": b'{"LineItems":[{"AccountCode":"043","ItemID":"x","Tracking":[{"TrackingCategoryID":"A","TrackingOptionID":"same","Option":"West"},{"TrackingCategoryID":"B","Name":"Delivery region","Option":"West"}]}]}',
        }
        rows = directory(
            files, dict(zip(files, ("TrackingCategories", "Items", "Invoices"))), True
        )
        self.assertEqual(
            {
                r["parent"]: r["references"]
                for r in rows
                if r["kind"] == "TrackingOption"
            },
            {"A": 1, "B": 0},
        )
        self.assertEqual(
            {r["name"] for r in rows if r["status"] == "Check source ID"},
            {"043", "West"},
        )
        self.assertEqual(next(r["references"] for r in rows if r["name"] == "Ink"), 1)
        refs = transaction_categories(
            {"DepositToAccountRef": {"value": "9"}},
            {"Account": {"9": {"Name": "Savings"}}},
        )
        self.assertEqual(refs[0]["name"], "Savings")

    def test_xero_periods_keep_original_names_with_one_category(self):
        source = self.root / "split"
        source.mkdir()
        (source / "tenant.json").write_text('{"tenantName":"Split periods"}')
        for name in ("journals-2024", "journals-2025-01", "transactions-2025-01-20"):
            (source / (name + ".jsonl")).write_text(
                '{"AccountID":"zero","AccountName":"Deposits"}\n'
            )
        key = connectors.store(self.db, connectors.XERO, source)
        review = import_review.review(self.db, key)
        coverage = {r["name"]: r for r in review["receipt"]["coverage"]}
        self.assertEqual(coverage["Journals"]["count"], 2)
        self.assertEqual(coverage["BankTransactions"]["state"], "saved")
        self.assertEqual(
            coverage["Journals"]["files"],
            ["journals-2024.jsonl", "journals-2025-01.jsonl"],
        )
        self.assertIn(
            "Bank transactions · 2025-01-20", [r["label"] for r in review["files"]]
        )
        self.assertEqual(review["receipt"]["categories"][0]["references"], 3)
