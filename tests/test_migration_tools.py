"""Disposable-book tests for continuing work after an import."""

from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from tests.sample_book import initialize_sample
import operations as o
from migration_tools import catalog, connections


def write(path, op, **fields):
    return o.mutate(path, dict(op=op, request=uuid.uuid4().hex,
                               version=o.snapshot(path)["company"]["version"], **fields))


def synthetic(folder):
    path = Path(folder) / (initialize_sample(Path(folder), "Integration example") + ".sqlite")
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

    def test_full_source_terms_and_legacy_draft_guard(self):
        for key in (1, 2):
            with self.subTest(form=key):
                draft = write(self.path, "draft", fromSourceForm=key)
                with o.transaction(self.path, True) as (conn, _):
                    # Reproduce a saved full draft from before quantity tracking.
                    conn.exec_driver_sql("DELETE FROM form_batches WHERE form=?", (key,))
                state = o.snapshot(self.path)
                payload = next(r["payload"] for r in state["drafts"] if r["id"] == draft)
                line = payload["items"][0]
                changes = [dict(items=[dict(line, **change)]) for change in (
                    dict(qty="5"), dict(qty="3"), dict(rate="11"), dict(product="Other"), dict(taxable=True)
                )]
                changes += [dict(taxRate="8"), dict(currency="CAD")]
                if key == 1:
                    changes.append(dict(invoice=dict(payload["invoice"], discount="10")))
                else:
                    changes.append(dict(items=[dict(line, amount="50.00")]))
                for edit in changes:
                    for op in ("draft", "post"):
                        with self.subTest(edit=edit, op=op), self.assertRaises(ValueError):
                            write(self.path, op, draft=draft, **(payload | edit))
                unchanged = o.snapshot(self.path)
                self.assertEqual(state["drafts"], unchanged["drafts"])
                self.assertEqual(state["acts"], unchanged["acts"])
                saved = write(self.path, "draft", draft=draft, **(payload | {"description": "Checked"}))
                posted = write(self.path, "post", draft=saved, **payload)
                self.assertEqual(o.snapshot(self.path)["sourceForms"][key-1]["activity"], posted)
                with self.assertRaises(ValueError):
                    write(self.path, "draft", fromSourceForm=key)

    def test_legacy_full_void_releases_once_and_keeps_history(self):
        for key in (1, 2):
            draft = write(self.path, "draft", fromSourceForm=key)
            payload = next(r["payload"] for r in o.snapshot(self.path)["drafts"] if r["id"] == draft)
            posted = write(self.path, "post", draft=draft, **payload)
            with o.transaction(self.path, True) as (conn, _):
                conn.exec_driver_sql("DELETE FROM form_batches WHERE form=?", (key,))
            write(self.path, "correct", id=posted, mode="Void", reason="Needs correction")
            form = o.snapshot(self.path)["sourceForms"][key-1]
            self.assertIsNone(form["activity"])
            self.assertEqual(form["availableLines"][0]["remaining"], "4")
            draft = write(self.path, "draft", fromSourceForm=key)
            with self.assertRaises(ValueError):
                write(self.path, "draft", fromSourceForm=key)
            replacement = write(self.path, "post", draft=draft, **payload)
            parts = o.snapshot(self.path)["sourceForms"][key-1]["parts"]
            self.assertEqual([(p["activity"], p["corrected"]) for p in parts],
                             [(posted, True), (replacement, False)])

    def test_full_invoice_with_fractional_cent_extension(self):
        with o.transaction(self.path, True) as (conn, _):
            template = json.loads(conn.exec_driver_sql("SELECT template FROM source_forms WHERE id=1").scalar())
            template["items"][0].update(qty="0.3335", amount="3.34")
            conn.exec_driver_sql("UPDATE source_forms SET template=? WHERE id=1", (json.dumps(template),))
        with self.assertRaises(ValueError):
            write(self.path, "draft", fromSourceForm=1, quantities=["0.1"])
        draft = write(self.path, "draft", fromSourceForm=1)
        payload = next(r["payload"] for r in o.snapshot(self.path)["drafts"] if r["id"] == draft)
        posted = write(self.path, "post", draft=draft, **payload)
        self.assertEqual(next(a["total"] for a in o.snapshot(self.path)["acts"] if a["id"] == posted), 334)

    def test_count_rejects_warehouse_aliases_without_writing(self):
        before = o.snapshot(self.path)
        for alias in ("Front  Bay", "  FRONT\tbay ", "front\u00a0bay", "Front\nBay"):
            with self.subTest(alias=alias), self.assertRaisesRegex(ValueError, "once"):
                write(self.path, "stockCount", item="A", locations=[
                    dict(warehouse="Front Bay", quantity="1"),
                    dict(warehouse=alias, quantity="2"),
                ])
        after = o.snapshot(self.path)
        self.assertEqual(before["stockCounts"], after["stockCounts"])
        self.assertEqual(before["company"]["version"], after["company"]["version"])
        # A new physical count is a new observation even for the same warehouse.
        for quantity in ("1", "2"):
            write(self.path, "stockCount", item="A", locations=[
                dict(warehouse="Front Bay", quantity=quantity),
                dict(warehouse="Front Bay 2", quantity="1"),
            ])
        final = o.snapshot(self.path)
        self.assertEqual([c["difference"] for c in final["stockCounts"]], ["0", "-1"])
        self.assertEqual(final["acts"], before["acts"])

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
