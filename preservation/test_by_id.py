"""Exercise nested reports, attachments, missing references and recovery together."""

from contextlib import closing
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import archive
import capture
import import_review
import portable
import qbo_backup as backup
import qbo_migration
import qbo_recovery
from preservation import by_id
from tests.test_qbo_backup import END, START, FILE, response
from tests.test_qbo_inventory import StockSource
from tests.test_qbo_reads import failure


class Company(StockSource):
    def __init__(self):
        super().__init__()
        self.windows = []
        self.requests = []
        self.refused = set()
        self.stop = None
        self.split = False
        self.ids = ["51", "98", "98"]
        self.rows["Attachable"][0]["AttachableRef"].append(
            {"EntityRef": {"type": "ChangeOrder", "value": "201"}}
        )
        self.rows["Vendor"][0]["CustomField"] = [
            {
                "Name": "Note",
                "StringValue": "ChangeOrder",
                "value": "Change Order",
                "id": "404",
            }
        ]
        self.extra = {
            "inventoryadjustment/98": dict(
                InventoryAdjustment=dict(
                    Id="98", TxnDate="2026-01-18", PrivateNote="Nonposting detail"
                )
            ),
            "changeorder/201": dict(
                ChangeOrder=dict(
                    Id="201", ChangeOrderRef=dict(value="202"), DocNumber="CO-201"
                )
            ),
            "changeorder/202": dict(
                ChangeOrder=dict(
                    Id="202", LinkedTxn=[dict(TxnId="201", TxnType="ChangeOrder")]
                )
            ),
        }

    def __call__(self, path, params, *args):
        if path.startswith(("inventoryadjustment/", "changeorder/")):
            self.requests.append(path)
            if path == self.stop:
                raise InterruptedError
            if path in self.refused:
                raise failure(403)
            if path in self.extra:
                return response(self.extra[path])
        if path == "reports/TransactionList" and params.get("transaction_type"):
            assert params["transaction_type"] == "InventoryQuantityAdjustment"
            start, end = params["start_date"], params["end_date"]
            self.windows.append((start, end))
            if self.split and (start, end) == (START, END):
                raise failure(413)
            cells = [
                dict(
                    ColData=[
                        dict(id=i, value="Inventory Qty Adjustment"),
                        dict(value="2026-01-18"),
                    ]
                )
                for i in self.ids
                if start <= "2026-01-18" <= end
            ]
            return response(
                dict(
                    Header=dict(
                        ReportName="TransactionList",
                        StartPeriod=start,
                        EndPeriod=end,
                        Option=[
                            dict(Name="NoReportData", Value=str(not cells).lower())
                        ],
                    ),
                    Columns=dict(
                        Column=[
                            dict(ColTitle="Transaction Type"),
                            dict(ColTitle="Date"),
                        ]
                    ),
                    Rows=dict(Row=[dict(type="Section", Rows=dict(Row=cells))])
                    if cells
                    else {},
                )
            )
        return super().__call__(path, params, *args)


class IndividualRecords(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(
            closing(archive.connect(self.root / "archive.sqlite"))
        )
        self.source = Company()
        self.enterContext(patch.object(backup, "connection", return_value=self.source))
        self.enterContext(patch.object(backup, "signed_file", return_value=FILE))

    def save(self):
        return backup.backup(
            self.db, "123", "sandbox", START, END, self.root / "unused"
        )

    def test_new_ids_and_cycle_survive_zip_without_inventing_postings(self):
        self.source.split = True
        key, meta = self.save()
        self.assertEqual(len(self.source.windows), 3)
        self.assertCountEqual(
            self.source.requests,
            [
                "inventoryadjustment/51",
                "inventoryadjustment/98",
                "changeorder/201",
                "changeorder/202",
            ],
        )
        self.assertEqual(meta["blocked"], ["ChangeOrder"])
        self.assertEqual(
            meta["datasets"]["InventoryAdjustment"]["discovery"]["verifiedWindows"], 2
        )
        self.assertEqual(meta["counts"]["ChangeOrder"], 2)
        self.assertEqual(meta["counts"]["InventoryAdjustment"], 2)
        stream = io.BytesIO()
        portable.write_zip(self.db, key, stream)
        with zipfile.ZipFile(stream) as z:
            receipt = json.loads(z.read("receipt.json"))
            self.assertIn(b"Saved 2 of 2 identified records", z.read("Start here.html"))
            self.assertEqual(
                next(
                    r for r in receipt["coverage"] if r["name"] == "InventoryAdjustment"
                )["discovery"]["reportIds"],
                2,
            )
            self.assertIn(
                b"Nonposting detail", z.read("capture/inventory_adjustment.jsonl")
            )
            self.assertIn(b"CO-201", z.read("capture/change_order.jsonl"))
        with closing(archive.connect(self.root / "destination.sqlite")) as db:
            portable.import_zip(db, io.BytesIO(stream.getvalue()), key)
            verified = import_review.verify_workspace(db, key, self.root)
            self.assertEqual(verified["journals"], 9)
            self.assertEqual(verified["transactionCounts"]["linkedOnly"], 1)
            self.assertEqual(verified["balanceProof"]["transactions"], 9)

    def test_fault_and_unidentifiable_rows_keep_originals(self):
        self.source.ids += ["", "../../other"]
        self.source.refused = {"changeorder/202", "inventoryadjustment/98"}
        key, meta = self.save()
        self.assertCountEqual(meta["blocked"], by_id.KINDS)
        files = dict(capture.verified_files(self.db, key))
        for kind in by_id.KINDS:
            info = meta["datasets"][kind]
            self.assertEqual(info["count"], 1)
            self.assertEqual(info["state"], "partial")
            self.assertEqual(len(info["responses"]), 2)
            self.assertIn(b"Fault", files[info["responses"][-1]["path"]])
        self.assertEqual(len(self.source.requests), 4)
        self.assertEqual(
            meta["datasets"]["InventoryAdjustment"]["discovery"]["verifiedWindows"], 0
        )
        _, controls = qbo_migration.convert(self.db, key)
        self.assertEqual(json.loads(controls)["transactions"], 9)

    def test_edited_adjustment_file_cannot_authorize_conversion(self):
        key, _ = self.save()
        folder = self.root / "changed"
        capture.restore(self.db, key, folder)
        path = folder / "inventory_adjustment.jsonl"
        path.write_bytes(
            path.read_bytes().replace(b"Nonposting detail", b"Edited value")
        )
        changed = backup.c.store(self.db, backup.c.QBO, folder)
        with self.assertRaisesRegex(ValueError, "original QuickBooks responses"):
            qbo_migration.convert(self.db, changed)

    def test_partial_record_capture_rebuilds_completed_reads(self):
        self.source.stop = "changeorder/202"
        with self.assertRaises(InterruptedError):
            self.save()
        key, meta = qbo_recovery.recover(
            self.db, qbo_recovery.pending(self.db)[0]["id"]
        )
        self.assertTrue(meta["incompleteRecords"])
        self.assertEqual(meta["counts"]["ChangeOrder"], 1)
        self.assertEqual(
            import_review.review(self.db, key, "change_order.jsonl", "CO-201")["total"],
            1,
        )
        with self.assertRaisesRegex(ValueError, "Interrupted record capture"):
            qbo_migration.convert(self.db, key)

    def test_earlier_history_and_explicit_empty_period(self):
        self.source.rows["Item"][-1]["InvStartDate"] = "2025-12-15"
        key, meta = self.save()
        self.assertEqual(
            self.source.windows, [("2025-12-15", "2025-12-31"), (START, END)]
        )
        check = meta["datasets"]["InventoryAdjustment"]["discovery"]
        self.assertEqual(check["verifiedWindows"], 2)
        self.assertEqual(check["start"], "2025-12-15")
        receipt = import_review.review(self.db, key)["receipt"]
        row = next(r for r in receipt["coverage"] if r["name"] == "InventoryAdjustment")
        self.assertIn("2025-12-15", row["discoverySummary"])

    def test_late_secondary_reference_is_archive_only(self):
        self.source.extra["changeorder/202"]["ChangeOrder"]["LinkedTxn"].append(
            dict(TxnId="65", TxnType="InventoryAdjustment")
        )
        self.source.extra["inventoryadjustment/65"] = {
            "InventoryAdjustment": {"Id": "65", "TxnDate": "2025-04-12"}
        }
        key, meta = self.save()
        self.assertEqual(self.source.requests.count("inventoryadjustment/65"), 1)
        self.assertEqual(meta["counts"]["LinkedRecords"], 1)
        self.assertEqual(
            import_review.review(self.db, key, "linked_records.jsonl", "2025-04-12")[
                "total"
            ],
            1,
        )
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 9
        )
