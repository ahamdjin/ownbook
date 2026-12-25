"""Disposable-book tests for continuing work after an import."""

from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
import uuid

import operations as o
from migration_tools import catalog, connections


def write(path, op, **fields):
    return o.mutate(path, dict(op=op, request=uuid.uuid4().hex,
                               version=o.snapshot(path)["company"]["version"], **fields))


def synthetic(folder):
    path = Path(folder) / (o.initialize(Path(folder), "Integration example", True) + ".sqlite")
    initial = o.snapshot(path)
    asset = write(path, "account", role="CURRENT_ASSET", name="Inventory asset")
    revenue = next(a["id"] for a in initial["accounts"] if a["role"] == "OPERATING_REVENUE")
    with o.transaction(path, True) as (c, _):
        c.exec_driver_sql("CREATE TABLE source_stock(source_id TEXT PRIMARY KEY,asset INTEGER,body TEXT)")
        c.exec_driver_sql("INSERT INTO source_stock VALUES(?,?,?)", ("A", asset, json.dumps(dict(
            id="A", name="Wool roll", sku="W1", day="2025-01-01", quantity="3", value="30.00", asset="asset"))))
        c.exec_driver_sql("CREATE TABLE source_forms(id INTEGER PRIMARY KEY,body TEXT,template TEXT,draft INTEGER UNIQUE,activity INTEGER UNIQUE)")
        for form, party, kind, account in [("Estimate","Customer","Invoice",revenue),("PurchaseOrder","Vendor","Bill",asset)]:
            who = next(x for x in initial["contacts"] if x["kind"] == party)
            sale = kind=="Invoice"
            raw = dict(kind=form, title=form+" 500", sourceId="500", target=kind, links=[], files=[],
                       party=who["name"], contact=who["id"], status="Accepted" if sale else "Open",
                       day=date.today().isoformat(), amount="40", currency="USD", raw={"Line":[]},
                       categories=[],stockPurchase=not sale)
            line=dict(description="Delivery" if sale else "Wool roll", amount="40.00",
                      account=account, product="Delivery" if sale else "Wool roll", qty="4", rate="10", taxable=False)
            draft=dict(kind=kind, contact=who["id"], description=raw["title"], items=[line], taxRate="")
            if sale:
                draft["invoice"] = dict(terms="custom",reference=raw["title"])
            else:
                line["sourceStockId"]="A"
            c.exec_driver_sql("INSERT INTO source_forms(body,template) VALUES(?,?)",(json.dumps(raw),json.dumps(draft)))
    return path


class MigrationTools(unittest.TestCase):
    def setUp(self):
        self.path = synthetic(self.enterContext(tempfile.TemporaryDirectory()))

    def test_column_mapping_review_and_atomic_retry(self):
        p = dict(body='Label,Price,Notes,Income account\n"Setup, DNS",20.50,Text,Service revenue\nSetup,wrong,More,Service revenue')
        with o.transaction(self.path, False) as (c,_):
            result = catalog.prepare(c,p,o.chart(c))
            self.assertIn("name", result["errors"][0])
            p["mapping"]=dict(result["mapping"],name=0)
            result = catalog.prepare(c,p,o.chart(c))
            self.assertIn("Row 3",result["errors"][0])
            self.assertEqual(result["ignored"],["Notes"])
        before = o.snapshot(self.path)
        with self.assertRaises(ValueError):
            write(self.path,"importProducts",**p)
        self.assertEqual(before["products"],o.snapshot(self.path)["products"])
        p.update(op="importProducts",request="import-1",body=p["body"].replace("wrong","90"),
                 version=before["company"]["version"])
        ids=o.mutate(self.path,p)
        self.assertEqual(ids,o.mutate(self.path,p))
        self.assertEqual(len(ids),2)
        p.pop("version");p.pop("request")
        with self.assertRaisesRegex(ValueError,"already exists"):
            write(self.path,**p)
        self.assertEqual(before["acts"],o.snapshot(self.path)["acts"])

    def test_portions_and_reverse_links(self):
        for key in (1,2):
            for qty in ("1","3"):
                with self.assertRaises(ValueError):
                    write(self.path,"draft",fromSourceForm=key,quantities=["5"])
                d=write(self.path,"draft",fromSourceForm=key,quantities=[qty])
                state=o.snapshot(self.path)
                payload=next(r["payload"] for r in state["drafts"] if r["id"]==d)
                with self.assertRaises(ValueError):
                    write(self.path,"post",**dict(payload,draft=d,items=[dict(payload["items"][0],qty="10")]))
                posted=write(self.path,"post",draft=d,**payload)
                state=o.snapshot(self.path)
                act=next(a for a in state["acts"] if a["id"]==posted)
                self.assertEqual(act["total"],int(qty)*1000)
                self.assertEqual(act["connections"]["forms"],[key])
                row=state["sourceForms"][key-1]
                if qty=="1":
                    self.assertEqual(row["availableLines"][0]["remaining"],"3")
                    self.assertIsNone(row["activity"])
                else:
                    self.assertEqual(row["activity"],posted)
                    self.assertEqual(len(row["parts"]),2)
            with self.assertRaises(ValueError):
                write(self.path,"draft",fromSourceForm=key)
        self.assertEqual(state["openingStock"][0]["quantity"],"3")
        self.assertEqual(state["stockPosition"][0]["tracked"],"7")
        self.assertEqual(float(state["stockPosition"][0]["trackedValue"]),70)
        self.assertEqual(o.check(self.path)["entries"],26)
        write(self.path,"correct",id=posted,mode="Void",reason="Wrong portion")
        reopened=o.snapshot(self.path)
        self.assertEqual(reopened["stockPosition"][0]["tracked"],"4")
        self.assertEqual(reopened["sourceForms"][1]["availableLines"][0]["remaining"],"3")
        self.assertTrue(reopened["sourceForms"][1]["parts"][-1]["corrected"])

    def test_warehouse_count_is_audit_only(self):
        before=o.snapshot(self.path)
        rows=[dict(warehouse="Front",quantity="2"),dict(warehouse="Store",quantity="0.50")]
        with self.assertRaisesRegex(ValueError,"once"):
            write(self.path,"stockCount",item="A",locations=[rows[0],dict(rows[0],warehouse=" FRONT ")])
        write(self.path,"stockCount",item="A",locations=rows)
        after=o.snapshot(self.path)
        self.assertEqual(after["stockCounts"][0]["difference"],"-0.50")
        self.assertEqual(before["openingStock"],after["openingStock"])
        self.assertEqual(before["acts"],after["acts"])

    def test_explicit_links_only(self):
        def record(i,party):
            return dict(id=i,contact=party,links=[],imported=True,detail=dict(sourceEntity="Invoice",sourceId="42"))
        payment=record(1,9)
        payment["detail"]=dict(sourceEntity="Payment",sourceId="42",sourceLines=[
            {"LinkedTxn":[dict(TxnType="Invoice",TxnId="42")]}])
        invoice=record(2,9)
        connections.connect([payment,invoice],[])
        self.assertEqual(invoice["connections"]["entries"],[1])
        connections.connect([payment,invoice,record(3,9)],[])
        self.assertEqual(payment["connections"]["entries"],[])
        connections.connect([payment,record(4,8)],[])
        self.assertEqual(payment["connections"]["entries"],[])
