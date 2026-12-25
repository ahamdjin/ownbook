import base64
import json
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path

import invoicing
import operations as o


class InvoiceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.path = root / (o.initialize(root, "Studio") + ".sqlite")
        self.version = 0
        self.who = self.save("invoiceCustomer", name="Example", email="c@example.test", address="100 Main")
        self.accounts = {x["name"]: x["id"] for x in self.view()["accounts"]}
        self.revenue = self.accounts["Service revenue"]
        self.today = date.today()
        self.payload = dict(kind="Invoice", contact=self.who, description="Internal",
            invoice=dict(terms="15", number="A-001", discountType="percent", discount="10",
                         notes="Thank you", reference="PO-111", shipping="12 Example"),
            day=str(self.today), due=str(self.today+timedelta(days=15)), taxRate="8.25",
            items=[dict(product="Design", qty="2.5", rate="125.50", account=self.revenue,
                        unit="Hour", amount="1.00"),
                   dict(description="Materials", qty="1", rate="20", account=self.revenue,
                        taxable=False)])

    def view(self):
        return o.snapshot(self.path)

    def save(self, op, **values):
        result = o.mutate(self.path, dict(values, op=op, version=self.version, request=uuid.uuid4().hex))
        self.version += 1
        return result

    def test_totals_and_partial_payment(self):
        expected = invoicing.price(self.payload)
        self.assertEqual((expected["subtotal"], expected["discount"], expected["taxable"],
                          expected["tax"], expected["total"]), (33375, 3338, 28237, 2330, 32367))
        key = self.save("post", **self.payload)
        doc = self.view()["acts"][0]
        self.assertEqual(doc["total"], 32367)
        self.assertEqual(doc["detail"]["invoice"]["pricing"], expected)
        self.assertEqual(self.view()["reports"]["pl"]["Income"], 30037)
        self.save("post", kind="Receipt", bank=self.accounts["Checking"], day=str(self.today),
                  contact=self.who, amount="100", allocations=[dict(id=key, amount="100")])
        self.assertEqual(self.view()["acts"][-1]["balance"], 22367)
        o.check(self.path)

    def test_fixed_discount_and_rounding(self):
        self.payload["invoice"].update(discountType="amount",discount="0.01")
        self.payload["items"] = [dict(qty="1",rate="1",account=self.revenue)]*3
        self.assertEqual(invoicing.price(self.payload)["net"], [99,100,100])
        self.save("post", **self.payload)
        self.assertEqual(self.view()["acts"][0]["total"], 324)
        o.check(self.path)

    def test_guardrails_and_unique_number(self):
        for k, value in (("discount","120"), ("discount","-1"), ("terms","60")):
            with self.assertRaises(ValueError):
                self.save("post", **dict(self.payload,invoice=dict(self.payload["invoice"],**{k:value})))
        self.assertFalse(self.view()["acts"])
        self.save("post", **self.payload)
        another = self.save("invoiceCustomer",name="Other")
        with self.assertRaisesRegex(ValueError,"number already in use"):
            self.save("post", **dict(self.payload,contact=another))
        self.assertEqual(len(self.view()["acts"]),1)

    def test_settings_snapshot_and_catalog(self):
        self.save("invoiceSettings",settings=dict(template="Modern",color="#448888",terms="7",business="First"))
        product = dict(name="Design",account=self.revenue,rate="55",taxable=True,unit="Hour")
        key = self.save("product",product=product)
        self.save("product", product=dict(product,id=key,rate="60"))
        self.assertEqual(self.view()["products"][0]["rate"],"60")
        with self.assertRaises(ValueError):
            self.save("product", product=dict(product,account=self.accounts["Checking"]))
        posted = self.save("post", **self.payload)
        self.save("invoiceSettings", settings=dict(business="Second"))
        self.save("editDocument", id=posted, **self.payload)
        self.assertEqual(self.view()["acts"][0]["detail"]["invoice"]["branding"]["business"],"First")
        self.assertEqual(self.view()["invoiceSettings"]["business"],"Second")
        o.check(self.path)

    def test_file_roundtrip_and_bad_upload_rollback(self):
        pdf = base64.b64encode(b"%PDF-1.4\n%%EOF").decode()
        f = dict(name="terms.pdf",mime="application/pdf",data=pdf)
        self.payload["invoice"]["files"] = [f]
        draft = self.save("draft", **self.payload)
        b = self.view()
        self.assertNotIn(pdf, json.dumps(b))
        self.assertFalse(b["acts"])
        with self.assertRaises(ValueError):
            self.save("invoiceSettings",settings=dict(logo=f))
        self.save("post",draft=draft,**b["drafts"][0]["payload"])
        item = self.view()["acts"][0]["detail"]["invoice"]["files"][0]
        with o.book.readonly(self.path) as db:
            self.assertEqual(db.execute("SELECT content FROM invoice_files WHERE id=?",(item["id"],)).fetchone()[0],
                             base64.b64decode(pdf))
            self.assertFalse(any(pdf in r[0] for r in db.execute("SELECT payload FROM actions")))

    def test_repeat_gets_new_number_and_preserves_terms(self):
        yesterday = self.today-timedelta(days=1)
        self.save("post",**dict(self.payload,day=str(yesterday),due=str(yesterday+timedelta(days=15)),frequency="Daily"))
        self.assertEqual(self.view()["schedules"][0]["total"], 32367)
        self.save("run", id=self.view()["schedules"][0]["id"])
        latest, first = self.view()["acts"]
        self.assertNotEqual(latest["detail"]["invoice"]["number"],first["detail"]["invoice"]["number"])
        self.assertEqual(latest["due"],self.payload["due"])
        self.assertEqual(latest["total"],32367)
        o.check(self.path)

    def test_foreign_total_and_restrictions(self):
        foreign = dict(self.payload, currency="EUR", rate="1.25")
        with self.assertRaises(ValueError):
            self.save("post",**foreign)
        self.save("post",**dict(foreign,taxRate=""))
        a=self.view()["acts"][0]
        self.assertEqual(a["detail"]["foreignTotal"],30037)
        self.assertEqual(a["total"],37546)
        o.check(self.path)
