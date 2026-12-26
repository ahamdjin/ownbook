import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import crm
import operations as o
import ledger_views
import invoice_requests


class InvoiceRequestTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / (o.initialize(Path(tmp.name), "QA") + ".sqlite")
        self.company = dict(source="companies", uid=str(uuid4()), name="Sample Studio")
        self.deal = dict(
            uid=str(uuid4()),
            name="Project",
            amount="50.25",
            company=self.company["uid"],
            person=str(uuid4()),
        )
        self.records = [self.deal]
        for name, value in [
            ("deals", self.records),
            ("directory", {"companies:" + self.company["uid"]: self.company}),
        ]:
            stub = patch.object(crm, name, return_value=value)
            stub.start()
            self.addCleanup(stub.stop)

    def state(self):
        return o.snapshot(self.path)

    def save(self, **payload):
        return o.mutate(
            self.path,
            dict(
                payload,
                version=self.state()["company"]["version"],
                request=str(uuid4()),
            ),
            deal=crm.deal_link(self.deal),
        )

    def post_draft(self, draft):
        self.save(**draft["payload"], op="post", draft=draft["id"])

    def test_deal_to_draft_to_payment(self):
        self.assertEqual(invoice_requests.prepare(self.path), [1])
        self.assertEqual(invoice_requests.prepare(self.path), [])
        (draft,) = self.state()["drafts"]
        self.assertFalse(self.state()["acts"])
        with self.assertRaisesRegex(ValueError, "existing draft"):
            self.save(**draft["payload"], op="draft")
        self.post_draft(draft)
        with self.assertRaisesRegex(ValueError, "already has an invoice"):
            self.save(**draft["payload"], op="post")
        self.assertEqual(invoice_requests.prepare(self.path), [])
        state = self.state()
        (doc,) = state["acts"]
        bank = next(a["id"] for a in state["accounts"] if a["role"] == "BANK")
        self.save(
            op="post",
            kind="Receipt",
            day=state["today"],
            contact=doc["contact"],
            bank=bank,
            amount="50.25",
            allocations=[dict(id=doc["id"], amount="50.25")],
        )
        rows = ledger_views.project(self.path.stem, self.state())["transactions"]
        self.assertEqual(len(rows), 2)
        for r in rows:
            for k, v in crm.deal_link(self.deal).items():
                self.assertEqual(r[k], v)
        self.assertEqual(
            next(r for r in rows if r["entryKind"] == "Invoice")["paymentState"], "Paid"
        )

    def test_no_draft_for_unpriceable_or_unlinked_deal(self):
        self.records[:] = [
            dict(self.deal, amount=None),
            dict(self.deal, company=None, person=None),
            dict(self.deal, company=str(uuid4())),
        ]
        self.assertFalse(invoice_requests.prepare(self.path))
        self.assertEqual(self.state()["company"]["version"], 0)

    def test_wrong_customer_or_workspace_rejected(self):
        invoice_requests.prepare(self.path)
        d = self.state()["drafts"][0]
        bad = dict(
            d["payload"], op="post", draft=d["id"], version=1, request="mismatch"
        )
        with self.assertRaisesRegex(ValueError, "Verify the opportunity"):
            o.mutate(self.path, bad)
        with self.assertRaisesRegex(ValueError, "point of contact"):
            o.mutate(
                self.path,
                bad,
                deal=crm.deal_link(dict(self.deal, company=str(uuid4()))),
            )
        self.assertEqual(self.state()["drafts"], [d])
        self.assertFalse(self.state()["acts"])

    def test_split_receipt_does_not_attribute_two_deals_to_one(self):
        self.records.append(dict(self.deal, uid=str(uuid4())))
        invoice_requests.prepare(self.path)
        for d in self.state()["drafts"]:
            self.deal = next(
                r for r in self.records if d["payload"]["opportunityId"] == r["uid"]
            )
            self.post_draft(d)
        state = self.state()
        bank = next(a["id"] for a in state["accounts"] if a["role"] == "BANK")
        self.save(
            op="post",
            kind="Receipt",
            day=state["today"],
            contact=state["acts"][0]["contact"],
            bank=bank,
            amount="100.50",
            allocations=[dict(id=doc["id"], amount="50.25") for doc in state["acts"]],
        )
        rows = ledger_views.project(self.path.stem, self.state())["transactions"]
        self.assertIsNone(
            next(r for r in rows if r["entryKind"] == "Receipt")["opportunityId"]
        )
