"""Company-specific collections survive pagination, interruption and re-export."""

from contextlib import closing
from pathlib import Path
import io
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import archive
from capture import verified_files
import import_review
import portable
import qbo_backup
import qbo_migration
import qbo_recovery
from preservation.test_pagination import PagingCompany
from tests.test_qbo_backup import END, FILE, START, response


class Company(PagingCompany):
    def __init__(self):
        super().__init__()
        self.reads = []

    def __call__(self, path, params, accept="application/json"):
        details = {
            "changeorder/621": dict(
                ChangeOrder=dict(
                    Id="621",
                    DocNumber="CO-621",
                    ProjectRef=dict(value="39298034", name="Kitchen remodel"),
                    LinkedTxn=[dict(TxnType="Estimate", TxnId="512")],
                )
            ),
            "inventoryadjustment/84": dict(
                InventoryAdjustment=dict(
                    Id="84",
                    TxnDate="2026-01-10",
                    PrivateNote="Returned stock",
                )
            ),
            "estimate/512": dict(Estimate=dict(Id="512", DocNumber="Q-512")),
        }
        if path in details:
            self.reads.append(path)
            return response(details[path])
        r = super().__call__(path, params, accept)
        if path != "query" or not params["query"].startswith("SELECT * FROM "):
            return r
        kind = params["query"].split()[3]
        page = r.json()["QueryResponse"]
        if kind == "Class":
            page["ProjectPhases"] = [dict(Id="1", Name="Planning")]
            page["Account"] = [
                dict(Id="1", Name="Unconfirmed account", AccountType="Bank")
            ]
            page["../path"] = [dict(Id="8", Name="Unsafe name")]
        if kind == "Customer" and page["startPosition"] == 3:
            page["Customer"][0]["InventoryAdjustmentRef"] = dict(value="84")
            page["ProjectPhases"] = [
                dict(
                    Id="2",
                    Name="Finishing",
                    ChangeOrderRef=dict(value="621"),
                    LinkedTxn=[dict(TxnType="ChangeOrder", TxnId="621")],
                    CustomField=[
                        dict(DefinitionId="77", Name="Phase code", StringValue="00008"),
                        dict(
                            Name="Untrusted",
                            FutureValue=dict(
                                ChangeOrderRef=dict(value="999"),
                                ProjectRef=dict(value="999", name="Ignore me"),
                            ),
                        ),
                    ],
                )
            ]
        return response(dict(QueryResponse=page))


class ExtraLists(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "source.sqlite"))
        )
        self.source = Company()
        self.enterContext(
            patch.object(qbo_backup, "connection", return_value=self.source)
        )
        self.enterContext(patch.object(qbo_backup, "signed_file", return_value=FILE))

    def save(self):
        return qbo_backup.backup(
            self.db, "123", "sandbox", START, END, self.root / "none"
        )

    def restore(self, key):
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        self.zip = self.enterContext(zipfile.ZipFile(stream))
        self.assertFalse(any(".." in n.split("/") for n in self.zip.namelist()))
        dest = self.enterContext(closing(archive.connect(self.root / "copy.sqlite")))
        portable.import_zip(dest, stream, key)
        self.assertEqual(
            dict(verified_files(self.db, key)), dict(verified_files(dest, key))
        )
        self.receipt = import_review.review(dest, key)["receipt"]
        row = next(
            x
            for x in self.receipt["coverage"]
            if x.get("sourceName") == "ProjectPhases"
        )
        self.assertEqual(
            (row["count"], row["state"], row["label"]), (2, "partial", "Project phases")
        )
        self.assertEqual(
            import_review.review(dest, key, row["file"], "Finishing")["total"], 1
        )
        fields = import_review.review(dest, key, field_entries=True)
        item = next(i for i in fields if i["values"].get("StringValue") == "00008")
        self.assertEqual((item["record"], item["file"]), (2, row["file"]))
        defs = self.receipt["customFields"]["definitions"]
        self.assertEqual(
            {g["scope"] for g in defs if g["definitionId"] == "77"},
            {"Customer", "Additional · ProjectPhases"},
        )
        self.assertIn(b"00008", self.zip.read("Browse/Custom fields/index.html"))
        # The browser reveals the enclosing disclosure on fragment navigation.
        page = self.zip.read(
            "Browse/Other/" + row["file"].removesuffix(".jsonl") + "-1.html"
        )
        self.assertIn(b'</summary><div id="row-2">', page)
        cats = self.receipt["categories"]
        self.assertFalse(any(c["id"] == "999" for c in cats))
        shadow = next(c for c in cats if c["name"] == "Unconfirmed account")
        self.assertEqual(shadow["status"], "Archive only")
        self.assertIsNone(shadow["role"])
        self.assertEqual(
            next(c for c in cats if c["kind"] == "Account" and c["id"] == "1")[
                "status"
            ],
            "Eligible account",
        )
        self.entries = import_review.review(dest, key, link_entries=True)
        self.assertFalse(any(x["target"]["id"] == "999" for x in self.entries))
        return dest

    def test_references_and_unfamiliar_fields(self):
        key, meta = self.save()
        self.assertCountEqual(
            self.source.reads,
            ["changeorder/621", "estimate/512", "inventoryadjustment/84"],
        )
        self.assertEqual(meta["counts"]["ChangeOrder"], 1)
        self.assertEqual(meta["counts"]["InventoryAdjustment"], 1)
        self.assertEqual(meta["counts"]["LinkedRecords"], 1)
        self.assertIn("estimate/512/pdf", self.source.calls)
        self.assertFalse(
            any("project/" in p or ".." in p or "999" in p for p in self.source.calls)
        )
        self.restore(key)
        self.assertEqual(
            next(c for c in self.receipt["categories"] if c["kind"] == "Project")[
                "name"
            ],
            "Kitchen remodel",
        )
        targets = {(r["pointer"], r["target"]["id"], r["state"]) for r in self.entries}
        self.assertIn(("/data/InventoryAdjustmentRef", "84", "matched"), targets)
        self.assertIn(("/ChangeOrderRef", "621", "matched"), targets)
        self.assertIn(("/LinkedTxn/0", "512", "recovered"), targets)
        self.assertIn(("/ProjectRef", "39298034", "missing"), targets)
        self.assertIn(
            b"ProjectPhases", self.zip.read("Browse/Other/change_order-1.html")
        )

    def test_interrupted_collection_replays_without_network(self):
        self.source.interrupt = True
        with self.assertRaises(InterruptedError):
            self.save()
        with patch.object(
            qbo_backup, "connection", side_effect=AssertionError("offline only")
        ):
            run = qbo_recovery.pending(self.db)[0]["id"]
            key, meta = qbo_recovery.recover(self.db, run)
            self.assertTrue(meta["incompleteRecords"])
            dest = self.restore(key)
            self.assertTrue(
                any(
                    r["target"]["id"] == "621" and r["state"] == "missing"
                    for r in self.entries
                )
            )
            with self.assertRaisesRegex(ValueError, "Interrupted record capture"):
                qbo_migration.convert(dest, key)
